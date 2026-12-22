"""The supervisor graph of the M6 multi-agent workflows (one LangGraph ``StateGraph``).

``resolve_scope -> supervise -> (dispatch -> run_subtask x N in parallel)* -> draft
-> verify (-> draft once more on "revise") -> approval_request -> approval_wait -> finalize``

* ``supervise`` produces a typed ``SupervisorPlan`` (fixed template, or the supervisor LLM
  for ``complex``), validated as a DAG (no cycles or unknown dependencies, at most
  ``MULTI_AGENT_MAX_SUBTASKS``) and persisted as ``agent_subtasks`` rows.
* ``dispatch`` folds finished subtask results into the state, expands a planning subtask
  into execution subtasks, skips subtasks whose dependency failed, and sends at most
  ``MULTI_AGENT_MAX_PARALLEL`` ready subtasks to ``run_subtask`` with LangGraph ``Send``.
  The branches of one wave run concurrently in one superstep; the next wave starts after
  the slowest one finished.
* ``run_subtask`` runs one worker agent: a bounded loop of typed actions (call one
  permitted tool through ``ToolRegistry.invoke``, or finish with the agent's output model),
  with a per-subtask timeout and one retry. Agents exchange only these typed outputs.
* ``verify`` checks the aggregated draft deterministically (citations, claim support) and
  sends it back to ``draft`` at most ``MULTI_AGENT_MAX_VERIFICATION_ROUNDS`` times.
* Approval reuses the M4 ``interrupt`` mechanism; the final answer cites only evidence that
  tools returned (``agents.evidence``), validated by ``ask.citations.validate_citations``.

Every node runs through the same wrapper semantics as the M4 graph (identity guard, lease,
cancel and deadline checks, span, progress with usage) and every node output is
checkpointed with ``durability="sync"``. Usage counters are merged with ``max`` because
parallel branches charge one shared ``Meter``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal, TypedDict
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send, interrupt
from pydantic import BaseModel

from devasya_api.agents import prompts as base_prompts
from devasya_api.agents import telemetry
from devasya_api.agents.evidence import extract_evidence, to_citations
from devasya_api.agents.graph import RunDeps
from devasya_api.agents.limits import (
    COUNTERS,
    AgentRunError,
    LeaseLostError,
    LimitReachedError,
    RunCancelledError,
)
from devasya_api.agents.llm import backoff_delay
from devasya_api.agents.multi import prompts
from devasya_api.agents.multi.dag import PlanError, blocked_by_failure, ready, validate_dag
from devasya_api.agents.multi.messages import (
    OUTPUT_MODELS,
    RUNTIME_FIELDS,
    AgentAction,
    SupervisorPlan,
    TaskPlan,
)
from devasya_api.agents.multi.specs import AGENT_SPECS, WORKER_AGENTS, permitted_tools
from devasya_api.agents.multi.verification import build_checker, cited_labels, verify_draft
from devasya_api.agents.multi.workflows import (
    EXPAND_EXECUTION,
    check_task_plan,
    expand_execution,
    template_plan,
)
from devasya_api.agents.store import PENDING_CHANGESET_STATUSES
from devasya_api.domain.roles import Role
from devasya_api.safety import neutralize, screen
from devasya_api.tools.registry import PermissionClass, ToolContext, ToolSpec

logger = logging.getLogger("devasya_api.agents.multi.graph")

SUBTASK_ATTEMPTS = 2  # one retry of a failed subtask
VERIFY_KEY = "verification"
RESERVED_KEYS = frozenset({VERIFY_KEY})
MAX_SUBTASK_OBSERVATIONS = 8
_PLAN_STATUS = {"cancelled": "skipped"}


def _merge(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    return {**(left or {}), **(right or {})}


def _max_usage(left: dict[str, int] | None, right: dict[str, int] | None) -> dict[str, int]:
    out = dict(left or {})
    for key, value in (right or {}).items():
        if isinstance(value, int):
            out[key] = max(out.get(key, 0), value)
    return out


class MultiState(TypedDict, total=False):
    """Checkpointed state of a supervisor run. JSON-compatible values only."""

    run_id: str
    workspace_id: str
    user_id: str
    workflow: str
    role: str
    tools: list[str]
    plan: list[dict[str, Any]]  # PlanStep view of the subtasks (run list / UI)
    subtasks: dict[str, dict[str, Any]]
    order: list[str]
    results: Annotated[dict[str, dict[str, Any]], _merge]  # written by run_subtask
    outputs: dict[str, dict[str, Any]]  # typed outputs, global evidence labels
    evidence: list[dict[str, Any]]
    fact_problems: list[str]
    changeset_ids: list[str]
    changesets: list[dict[str, Any]]
    draft: str | None
    draft_note: str | None
    draft_round: int
    feedback: list[str]
    verification: dict[str, Any] | None
    final_text: str | None
    cited: list[str]
    decided: dict[str, str]
    usage: Annotated[dict[str, int], _max_usage]
    # Send payload of run_subtask (never written to the main state)
    task: dict[str, Any]
    dependencies: dict[str, Any]
    summary: str | None
    answer: str | None
    citations: list[dict[str, Any]]


def initial_state(run: Any) -> MultiState:
    return {
        "run_id": str(run.id),
        "workspace_id": str(run.workspace_id),
        "user_id": str(run.user_id),
        "workflow": run.workflow,
        "usage": {},
        "results": {},
    }


class SubtaskError(Exception):
    """A subtask attempt failed (the run continues; dependents are skipped)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class SupervisorGraph:
    """Builds the compiled supervisor graph for one claimed run."""

    def __init__(self, deps: RunDeps) -> None:
        self.d = deps
        self._retry_reset_done = False
        self._checker = build_checker(deps.settings)

    # ------------------------------------------------------------------ plumbing
    async def _emit(
        self, event_type: str, payload: dict[str, Any], *, max_string: int = 300
    ) -> None:
        run = self.d.run
        await self.d.store.append_event(
            run.id,
            run.workspace_id,
            run.user_id,
            event_type,
            telemetry.sanitize_payload(payload, max_string=max_string),
        )

    async def _set_status(self, status: str, step: str | None = None) -> None:
        if not await self.d.store.set_status(self.d.run.id, self.d.run.owner, status, step):
            raise LeaseLostError
        if status != self.d.last_status:
            self.d.last_status = status
            await self._emit("status", {"status": status, **({"step": step} if step else {})})

    def _ctx(self, idempotency_key: str | None) -> ToolContext:
        run = self.d.run
        return ToolContext(
            user_id=run.user_id,
            workspace_id=run.workspace_id,
            origin="agent",
            session_factory=self.d.app_sessions,
            settings=self.d.settings,
            run_id=run.id,
            idempotency_key=idempotency_key,
            services=self.d.tool_services,
        )

    def _role_specs(self, tools: list[str]) -> dict[str, ToolSpec[Any, Any]]:
        out: dict[str, ToolSpec[Any, Any]] = {}
        for name in tools:
            spec = self.d.registry.get(name)
            if spec is not None:
                out[name] = spec
        return out

    def _absorb_usage(self, usage: dict[str, Any] | None) -> None:
        """Counters never go down: parallel branches share one meter."""
        for key in COUNTERS:
            value = (usage or {}).get(key, 0)
            if isinstance(value, int) and value > self.d.meter.counters[key]:
                self.d.meter.counters[key] = value

    def _node(
        self, name: str, fn: Callable[[Any], Awaitable[dict[str, Any]]]
    ) -> Callable[[Any], Awaitable[dict[str, Any]]]:
        """Same semantics as ``AgentGraph._node``: identity guard, lease/cancel/deadline
        checks, span, progress (plan + usage)."""

        async def run(state: Any) -> dict[str, Any]:
            run_row = self.d.run
            if state.get("run_id") != str(run_row.id) or state.get("user_id") != str(
                run_row.user_id
            ):
                raise AgentRunError("checkpoint_mismatch", "The run state does not match.")
            control = await self.d.store.control(run_row.id)
            if control is None or control["lease_owner"] != run_row.owner:
                raise LeaseLostError
            if control["cancel_requested_at"] is not None:
                raise RunCancelledError
            self._absorb_usage(state.get("usage"))
            self.d.meter.check_deadline()
            with telemetry.tracer.start_as_current_span(f"agent.node.{name}") as span:
                telemetry.set_attrs(
                    span,
                    **{
                        "agent.run_id": run_row.id,
                        "agent.workspace_id": run_row.workspace_id,
                        "agent.workflow": run_row.workflow,
                    },
                )
                started = time.perf_counter()
                update = await fn(state)
                telemetry.set_attrs(
                    span, **{"agent.duration_ms": round((time.perf_counter() - started) * 1000, 1)}
                )
            update["usage"] = self.d.meter.snapshot()
            ok = await self.d.store.progress(
                run_row.id,
                run_row.owner,
                plan=update.get("plan"),
                usage=update["usage"],
                step=name,
            )
            if not ok:
                raise LeaseLostError
            return update

        return run

    # ------------------------------------------------------------------ scope and plan
    async def resolve_scope(self, state: MultiState) -> dict[str, Any]:
        role = await self.d.registry.current_role(self._ctx(None))
        if role is None:
            raise AgentRunError("not_found", "Workspace not found.")
        await self._set_status("planning", "resolve_scope")
        specs = self.d.registry.available("agent", Role(role))
        return {"role": role.value, "tools": [s.name for s in specs]}

    def _agent_tools(self, state: MultiState) -> dict[str, list[str]]:
        role_specs = self._role_specs(state.get("tools", []))
        return {a: permitted_tools(a, list(role_specs), role_specs) for a in WORKER_AGENTS}

    async def supervise(self, state: MultiState) -> dict[str, Any]:
        workflow = self.d.run.workflow
        limit = self.d.settings.multi_agent_max_subtasks
        try:
            plan = template_plan(workflow, self.d.run.context)
        except PlanError as exc:
            raise AgentRunError("invalid_request", str(exc)) from exc
        source = "template"
        if plan is None:
            source = "llm"

            def check(out: SupervisorPlan) -> None:
                if any(s.key in RESERVED_KEYS for s in out.subtasks):
                    raise ValueError(f"the key {VERIFY_KEY!r} is reserved")
                validate_dag([(s.key, s.depends_on) for s in out.subtasks], max_nodes=limit)

            plan = await self.d.llm.json_call(
                prompts.supervisor_system(self._agent_tools(state), limit, SupervisorPlan),
                prompts.supervisor_user(self.d.run.request),
                SupervisorPlan,
                check=check,
            )
        try:
            order = validate_dag([(s.key, s.depends_on) for s in plan.subtasks], max_nodes=limit)
        except PlanError as exc:
            raise AgentRunError("invalid_plan", str(exc)) from exc
        subtasks = {
            s.key: {**s.model_dump(mode="json"), "status": "pending", "attempts": 0}
            for s in plan.subtasks
        }
        await self.d.store.add_subtasks(self.d.run, [subtasks[k] for k in order])
        await self._emit(
            "supervisor.plan",
            {
                "workflow": workflow,
                "source": source,
                "revision": 1,
                "subtasks": [
                    {k: subtasks[key][k] for k in ("key", "agent", "title", "depends_on")}
                    for key in order
                ],
            },
        )
        await self._set_status("running", "supervise")
        return {
            "subtasks": subtasks,
            "order": order,
            "plan": _plan_view(subtasks, order),
            "outputs": {},
            "evidence": [],
            "fact_problems": [],
            "changeset_ids": [],
            "changesets": [],
            "decided": {},
            "draft_round": 0,
            "feedback": [],
        }

    # ------------------------------------------------------------------ scheduling
    async def dispatch(self, state: MultiState) -> dict[str, Any]:
        subtasks = {k: dict(v) for k, v in state["subtasks"].items()}
        order = list(state["order"])
        outputs = dict(state.get("outputs", {}))
        evidence = list(state.get("evidence", []))
        fact_problems = list(state.get("fact_problems", []))
        changeset_ids = list(state.get("changeset_ids", []))
        changesets = list(state.get("changesets", []))
        results = state.get("results", {})
        update: dict[str, Any] = {}

        # Fold the results of the wave that just finished.
        for key in order:
            task = subtasks[key]
            if task["status"] != "running":
                continue
            result = results.get(key)
            if result is None or result.get("attempt") != task.get("attempts"):
                task["status"], task["error_code"] = "failed", "internal_error"
                continue
            task["status"] = result["status"]
            task["error_code"] = result.get("error_code")
            if result["status"] != "done":
                continue
            local_to_global: dict[str, str] = {}
            for entry in result.get("evidence", []):
                before = len(evidence)
                evidence = extract_evidence({"results": [entry]}, evidence)
                if len(evidence) > before:
                    local_to_global[entry["ref"]] = evidence[-1]["ref"]
                else:
                    same = _find_same(evidence, entry)
                    if same is not None:
                        local_to_global[entry["ref"]] = same
            output, invalid = _remap_refs(result.get("output") or {}, local_to_global)
            fact_problems += [f"unknown evidence label {r} in subtask {key}" for r in invalid]
            fact_problems += [
                f"unknown evidence label {r} in subtask {key}"
                for r in result.get("invalid_refs", [])
            ]
            outputs[key] = output
            for cs in result.get("changesets", []):
                if cs["id"] not in changeset_ids:
                    changeset_ids.append(cs["id"])
                    changesets.append(cs)
            await self.d.store.finish_subtask(
                self.d.run.id,
                self.d.run.owner,
                key,
                "done",
                output=telemetry.sanitize_payload(output, max_string=2000),
            )
            # plan_execute: the planning output becomes execution subtasks.
            if task.get("inputs", {}).get("expand") == EXPAND_EXECUTION:
                added = await self._expand(key, output, subtasks, order)
                if added is None:
                    task["status"], task["error_code"] = "failed", "invalid_plan"
                    await self.d.store.finish_subtask(
                        self.d.run.id, self.d.run.owner, key, "failed", error_code="invalid_plan"
                    )

        # A user retry of a failed run gives failed and skipped subtasks another chance
        # (after the last wave was folded, so its failures are included).
        if self.d.run.previous_status == "failed" and not self._retry_reset_done:
            self._retry_reset_done = True
            again = [k for k in order if subtasks[k]["status"] in ("failed", "skipped")]
            for key in again:
                subtasks[key]["status"] = "pending"
                subtasks[key]["error_code"] = None
            await self.d.store.reset_subtasks(self.d.run.id, self.d.run.owner, again)

        # Skip subtasks whose dependency did not succeed (transitively).
        while blocked := blocked_by_failure(subtasks, order):
            for key, dep in blocked:
                subtasks[key]["status"] = "skipped"
                subtasks[key]["error_code"] = "dependency_failed"
                await self.d.store.finish_subtask(
                    self.d.run.id,
                    self.d.run.owner,
                    key,
                    "skipped",
                    error_code="dependency_failed",
                )
                await self._emit(
                    "subtask.completed",
                    {
                        "key": key,
                        "agent": subtasks[key]["agent"],
                        "status": "skipped",
                        "outcome": "dependency_failed",
                    },
                )
                await self._emit("route", {"from": dep, "to": key, "reason": "dependency_failed"})

        wave = ready(subtasks, order)[: self.d.settings.multi_agent_max_parallel]
        for key in wave:
            subtasks[key]["status"] = "running"
            subtasks[key]["attempts"] = int(subtasks[key].get("attempts", 0)) + 1
            deps = subtasks[key]["depends_on"]
            await self._emit(
                "route",
                {
                    "from": "supervisor",
                    "to": subtasks[key]["agent"],
                    "reason": f"dependencies_met:{key}" if deps else f"ready:{key}",
                },
            )
        if not wave and not any(t["status"] == "done" for t in subtasks.values()):
            raise AgentRunError(
                "subtasks_failed", "No subtask of the workflow succeeded.", retryable=True
            )
        update.update(
            {
                "subtasks": subtasks,
                "order": order,
                "outputs": outputs,
                "evidence": evidence,
                "fact_problems": fact_problems[:30],
                "changeset_ids": changeset_ids,
                "changesets": changesets,
                "plan": _plan_view(subtasks, order),
            }
        )
        return update

    async def _expand(
        self,
        key: str,
        output: dict[str, Any],
        subtasks: dict[str, dict[str, Any]],
        order: list[str],
    ) -> list[str] | None:
        try:
            plan = TaskPlan.model_validate(output)
            added = expand_execution(
                plan,
                parent_key=key,
                existing=frozenset(subtasks),
                max_total=self.d.settings.multi_agent_max_subtasks,
            )
        except (PlanError, ValueError):
            return None
        for sub in added:
            subtasks[sub.key] = {**sub.model_dump(mode="json"), "status": "pending", "attempts": 0}
            order.append(sub.key)
        await self.d.store.add_subtasks(self.d.run, [subtasks[s.key] for s in added])
        await self._emit(
            "supervisor.plan",
            {
                "workflow": self.d.run.workflow,
                "source": f"expand:{key}",
                "revision": 2,
                "subtasks": [
                    {k: subtasks[s.key][k] for k in ("key", "agent", "title", "depends_on")}
                    for s in added
                ],
            },
        )
        return [s.key for s in added]

    @staticmethod
    def route_after_dispatch(state: MultiState) -> list[Send] | str:
        subtasks = state["subtasks"]
        running = [k for k in state["order"] if subtasks[k]["status"] == "running"]
        if not running:
            return "draft"
        outputs = state.get("outputs", {})
        sends = []
        for key in running:
            task = subtasks[key]
            sends.append(
                Send(
                    "run_subtask",
                    {
                        "run_id": state["run_id"],
                        "user_id": state["user_id"],
                        "workspace_id": state["workspace_id"],
                        "tools": state.get("tools", []),
                        "usage": state.get("usage", {}),
                        "task": task,
                        "dependencies": {d: outputs[d] for d in task["depends_on"] if d in outputs},
                    },
                )
            )
        return sends

    # ------------------------------------------------------------------ worker agents
    async def run_subtask(self, payload: dict[str, Any]) -> dict[str, Any]:
        task = payload["task"]
        key, agent = task["key"], task["agent"]
        attempt_no = int(task.get("attempts", 1))
        timeout = self.d.settings.multi_agent_subtask_timeout_seconds
        error_code = "subtask_failed"
        result: dict[str, Any] | None = None
        for attempt in range(SUBTASK_ATTEMPTS):
            if await self.d.store.start_subtask(self.d.run.id, self.d.run.owner, key) is None:
                raise LeaseLostError
            await self._emit(
                "subtask.started", {"key": key, "agent": agent, "attempt": attempt + 1}
            )
            with telemetry.tracer.start_as_current_span("agent.subtask") as span:
                telemetry.set_attrs(
                    span,
                    **{"agent.subtask": key, "agent.agent": agent, "agent.attempt": attempt + 1},
                )
                try:
                    async with asyncio.timeout(timeout):
                        result = await self._agent_loop(payload)
                except LimitReachedError:
                    raise
                except (AgentRunError, SubtaskError) as exc:
                    error_code = exc.code
                except TimeoutError:
                    error_code = "subtask_timeout"
                telemetry.set_attrs(
                    span, **{"agent.subtask.ok": result is not None, "agent.error_code": error_code}
                )
            if result is not None:
                break
            await self._emit(
                "subtask.completed",
                {
                    "key": key,
                    "agent": agent,
                    "status": "failed" if attempt + 1 >= SUBTASK_ATTEMPTS else "retrying",
                    "outcome": error_code,
                },
            )
            if attempt + 1 < SUBTASK_ATTEMPTS:
                await self.d.sleep(backoff_delay(attempt, rng=self.d.rng()))
                self.d.meter.check_deadline()
        if result is None:
            await self.d.store.finish_subtask(
                self.d.run.id, self.d.run.owner, key, "failed", error_code=error_code
            )
            return {
                "results": {
                    key: {"attempt": attempt_no, "status": "failed", "error_code": error_code}
                }
            }
        await self._emit(
            "subtask.completed",
            {
                "key": key,
                "agent": agent,
                "status": "done",
                "outcome": "proposed" if result["changesets"] else "ok",
            },
        )
        return {"results": {key: {"attempt": attempt_no, "status": "done", **result}}}

    async def _agent_loop(self, payload: dict[str, Any]) -> dict[str, Any]:
        task = payload["task"]
        key, agent = task["key"], task["agent"]
        spec = AGENT_SPECS[agent]
        model = OUTPUT_MODELS[agent]
        role_specs = self._role_specs(payload.get("tools", []))
        allowed = permitted_tools(agent, list(role_specs), role_specs)
        tool_specs = [role_specs[t] for t in allowed]
        system = prompts.agent_system(spec, tool_specs, model, spec.max_tool_calls)
        observations: list[dict[str, Any]] = []
        evidence: list[dict[str, Any]] = []
        steps: list[dict[str, Any]] = []
        changesets: list[dict[str, Any]] = []
        tool_calls = 0
        feedback: str | None = None
        max_tasks = self.d.settings.multi_agent_max_subtasks
        parsed: dict[str, BaseModel] = {}
        for iteration in range(spec.max_iterations):
            parsed.clear()

            def check(action: AgentAction) -> None:
                if action.action == "tool":
                    if not action.tool:
                        raise ValueError("a tool action needs a tool name")
                    return
                if action.output is None:
                    raise ValueError("a finish action needs an output")
                body = {
                    k: v for k, v in action.output.items() if k not in RUNTIME_FIELDS.get(agent, ())
                }
                out = model.model_validate(body)
                if isinstance(out, TaskPlan):
                    check_task_plan(out, max_tasks=max_tasks)
                parsed["out"] = out

            action = await self.d.llm.json_call(
                system,
                prompts.agent_user(
                    request=self.d.run.request,
                    key=key,
                    title=task["title"],
                    iteration=iteration,
                    inputs=task.get("inputs", {}),
                    dependencies=payload.get("dependencies", {}),
                    evidence=_prompt_evidence(evidence, self.d.settings.safety_injection_action),
                    observations=observations,
                    remaining_tools=spec.max_tool_calls - tool_calls,
                    feedback=feedback,
                ),
                AgentAction,
                check=check,
            )
            feedback = None
            if action.action == "finish":
                return self._finish_output(
                    agent, parsed["out"], evidence, steps, changesets, tool_calls
                )
            name = str(action.tool)
            if name not in allowed:
                await self._denied(agent, key, name)
                observations.append(
                    {
                        "step": iteration,
                        "tool": "denied",
                        "text": f"error tool_not_permitted: {name[:100]} is not available "
                        "to this agent and role.",
                    }
                )
                feedback = f"the tool {name[:100]!r} is not permitted; use only listed tools"
                continue
            if tool_calls >= spec.max_tool_calls:
                raise SubtaskError("agent_tool_budget")
            tool_calls += 1
            self.d.meter.charge_step()
            outcome = await self._invoke(
                role_specs[name], action.arguments, f"{self.d.run.id}:{key}:{iteration}", key
            )
            text = outcome["text"]
            if outcome["ok"]:
                evidence = extract_evidence(outcome["output"], evidence)
            text = await self._screen(text, agent=agent, key=key, tool=name)
            observations.append({"step": iteration, "tool": name, "text": text})
            observations = observations[-MAX_SUBTASK_OBSERVATIONS:]
            steps.append(
                {
                    "tool": name,
                    "ok": outcome["ok"],
                    "error_code": outcome["error_code"],
                    "changeset_id": outcome["changeset"]["id"] if outcome["changeset"] else None,
                }
            )
            if outcome["changeset"] is not None and all(
                c["id"] != outcome["changeset"]["id"] for c in changesets
            ):
                changesets.append(outcome["changeset"])
        raise SubtaskError("agent_iterations")

    def _finish_output(
        self,
        agent: str,
        out: BaseModel,
        evidence: list[dict[str, Any]],
        steps: list[dict[str, Any]],
        changesets: list[dict[str, Any]],
        tool_calls: int,
    ) -> dict[str, Any]:
        data = out.model_dump(mode="json")
        if agent == "knowledge":
            data["proposed_changesets"] = [c["id"] for c in changesets]
        if agent == "execution":
            data["steps"] = steps
            data["changeset_ids"] = [c["id"] for c in changesets]
        if agent == "research":
            # inferred relationships are never citations
            for fact in data.get("facts", []):
                if fact.get("status") == "inferred":
                    fact["evidence_refs"] = []
        local = {e["ref"] for e in evidence}
        invalid: list[str] = []
        for item in [*data.get("facts", []), *data.get("conflicts", [])]:
            refs = item.get("evidence_refs", [])
            invalid += [r for r in refs if r not in local]
            item["evidence_refs"] = [r for r in refs if r in local]
        return {
            "output": data,
            "evidence": evidence,
            "changesets": changesets,
            "invalid_refs": sorted(set(invalid)),
            "tool_calls": tool_calls,
        }

    async def _denied(self, agent: str, key: str, tool: str) -> None:
        with telemetry.tracer.start_as_current_span("agent.tool.denied") as span:
            telemetry.set_attrs(span, **{"agent.agent": agent, "agent.subtask": key})
        await self.d.store.record_security_event(
            self.d.run,
            category="tool_denied",
            severity="medium",
            detector="multi-agent-tool-policy",
            details={"agent": agent, "subtask": key, "tool": tool[:100], "reason": "not_permitted"},
        )

    async def _screen(self, text: str, *, agent: str, key: str, tool: str) -> str:
        """Prompt-injection screening of a tool observation before any model sees it."""
        settings = self.d.settings
        if not settings.safety_injection_screening:
            return text
        result = screen(text)
        if not result.flagged:
            return text
        await self.d.store.record_security_event(
            self.d.run,
            category="prompt_injection",
            severity="high" if result.score >= 0.8 else "medium",
            detector=result.detector,
            details={
                "agent": agent,
                "subtask": key,
                "tool": tool[:100],
                "categories": result.categories,
                "score": result.score,
                "spans": len(result.spans),
                "action": settings.safety_injection_action,
            },
        )
        return neutralize(text, result, settings.safety_injection_action)

    async def _invoke(
        self, spec: ToolSpec[Any, Any], arguments: dict[str, Any], call_key: str, subtask: str
    ) -> dict[str, Any]:
        """``ToolRegistry.invoke`` with the M4 retry rules (retryable failures of idempotent
        tools only, backoff with jitter) and the M4 tool events."""
        ctx = self._ctx(call_key)
        external = spec.permission in (
            PermissionClass.EXTERNAL_READ,
            PermissionClass.EXTERNAL_WRITE,
        )
        attempt = 0
        while True:
            self.d.meter.charge_tool_call(external=external)
            await self._emit(
                "tool.started",
                {
                    "call_id": call_key,
                    "tool": spec.name,
                    "permission": spec.permission.value,
                    "subtask": subtask,
                },
            )
            with telemetry.tracer.start_as_current_span("agent.tool") as span:
                result = await self.d.registry.invoke(ctx, spec.name, arguments)
                telemetry.set_attrs(
                    span,
                    **{
                        "agent.tool": spec.name,
                        "agent.tool.permission": spec.permission.value,
                        "agent.tool.ok": result.ok,
                        "agent.tool.error_code": result.error_code,
                        "agent.tool.duration_ms": result.duration_ms,
                        "agent.tool.attempt": attempt + 1,
                        "agent.subtask": subtask,
                    },
                )
            completed: dict[str, Any] = {
                "call_id": call_key,
                "tool": spec.name,
                "ok": result.ok,
                "duration_ms": result.duration_ms,
                "subtask": subtask,
            }
            if result.error_code:
                completed["error_code"] = result.error_code
            if result.changeset_id:
                completed["changeset_id"] = str(result.changeset_id)
            await self._emit("tool.completed", completed)
            if result.ok or not (result.retryable and spec.idempotent):
                break
            if attempt >= self.d.meter.limits.max_retries:
                break
            await self.d.sleep(backoff_delay(attempt, rng=self.d.rng()))
            self.d.meter.check_deadline()
            attempt += 1
        changeset: dict[str, Any] | None = None
        if result.ok and result.changeset_id is not None:
            output = result.output or {}
            summary = str(output.get("summary", ""))[:300]
            changeset = {
                "id": str(result.changeset_id),
                "operation_type": output.get("operation_type"),
                "page_id": output.get("page_id"),
                "summary": summary,
            }
            await self._emit(
                "changeset.proposed",
                {
                    "changeset_id": str(result.changeset_id),
                    "operation_type": output.get("operation_type"),
                    "page_id": output.get("page_id"),
                    "summary": summary[:200],
                    "subtask": subtask,
                },
            )
        text = (
            _compact_json(result.output)
            if result.ok
            else f"error {result.error_code}: {result.error_message or ''}"
        )
        return {
            "ok": result.ok,
            "output": result.output if result.ok else None,
            "error_code": result.error_code,
            "text": text,
            "changeset": changeset,
        }

    # ------------------------------------------------------------------ aggregation
    async def draft(self, state: MultiState) -> dict[str, Any]:
        order, subtasks = state["order"], state["subtasks"]
        note: str | None = None
        text = ""
        try:
            out = await self.d.llm.json_call(
                prompts.aggregator_system(),
                prompts.aggregator_user(
                    request=self.d.run.request,
                    workflow=self.d.run.workflow,
                    subtasks=[subtasks[k] for k in order],
                    outputs=state.get("outputs", {}),
                    evidence=_prompt_evidence(
                        state.get("evidence", []), self.d.settings.safety_injection_action
                    ),
                    changesets=state.get("changesets", []),
                    revision=state.get("draft_round", 0),
                    feedback=state.get("feedback", []),
                ),
                base_prompts.SummaryOutput,
            )
            text = out.text
        except LimitReachedError as exc:
            if exc.limit == "timeout":
                raise
            note = f"limit {exc.limit}"
        except AgentRunError as exc:
            note = exc.code
        return {"draft": text, "draft_note": note}

    async def verify(self, state: MultiState) -> dict[str, Any]:
        round_ = int(state.get("draft_round", 0))
        draft = state.get("draft") or ""
        evidence = list(state.get("evidence", []))
        if round_ == 0:
            deps = list(state["order"])[:16]
            await self.d.store.add_subtasks(
                self.d.run,
                [
                    {
                        "key": VERIFY_KEY,
                        "agent": "verification",
                        "title": "Verify the answer against the evidence",
                        "depends_on": deps,
                    }
                ],
            )
        if await self.d.store.start_subtask(self.d.run.id, self.d.run.owner, VERIFY_KEY) is None:
            raise LeaseLostError
        await self._emit(
            "subtask.started", {"key": VERIFY_KEY, "agent": "verification", "attempt": round_ + 1}
        )
        unavailable = await self._unavailable_refs(state, draft, evidence)
        outcome = verify_draft(
            draft,
            evidence,
            round_=round_,
            max_rounds=self.d.settings.multi_agent_max_verification_rounds,
            checker=self._checker,
            unavailable_refs=unavailable,
            fact_problems=state.get("fact_problems", []),
        )
        report = outcome.report.model_dump(mode="json")
        await self.d.store.finish_subtask(
            self.d.run.id,
            self.d.run.owner,
            VERIFY_KEY,
            "done",
            output=telemetry.sanitize_payload(report, max_string=1000),
        )
        await self._emit(
            "verification.completed",
            {
                "verdict": outcome.report.verdict,
                "unsupported_claims": len(outcome.report.unsupported_claims),
                "citation_problems": len(outcome.report.citation_problems),
                "confidence": outcome.report.confidence,
                "round": round_,
            },
        )
        await self._emit(
            "subtask.completed",
            {
                "key": VERIFY_KEY,
                "agent": "verification",
                "status": "done",
                "outcome": outcome.report.verdict,
            },
        )
        if outcome.report.verdict == "revise":
            await self._emit(
                "route", {"from": "verification", "to": "aggregator", "reason": "revise"}
            )
            return {
                "verification": report,
                "draft_round": round_ + 1,
                "feedback": outcome.feedback,
            }
        if outcome.report.verdict == "fail":
            await self.d.store.record_security_event(
                self.d.run,
                category="unsupported_claim",
                severity="low",
                detector=f"verification:{outcome.report.method}"[:64],
                details={
                    "unsupported": len(outcome.report.unsupported_claims),
                    "citation_problems": len(outcome.report.citation_problems),
                    "round": round_,
                },
            )
        return {"verification": report, "final_text": outcome.text, "cited": outcome.cited}

    async def _unavailable_refs(
        self, state: MultiState, draft: str, evidence: list[dict[str, Any]]
    ) -> list[str]:
        """Cited evidence whose block no longer exists (``get_citations``, when permitted)."""
        if "get_citations" not in state.get("tools", []):
            return []
        spec = self.d.registry.get("get_citations")
        if spec is None:
            return []
        cited = set(cited_labels(draft))
        by_block = {
            e["block_id"]: e["ref"] for e in evidence if e["ref"] in cited and e.get("block_id")
        }
        if not by_block:
            return []
        outcome = await self._invoke(
            spec,
            {"block_ids": list(by_block)[:20]},
            f"{self.d.run.id}:{VERIFY_KEY}:{state.get('draft_round', 0)}",
            VERIFY_KEY,
        )
        if not outcome["ok"]:
            return []
        found = {
            str(c.get("block_id"))
            for c in (outcome["output"] or {}).get("citations", [])
            if c.get("available", True)
        }
        return [ref for block, ref in by_block.items() if block not in found]

    # ------------------------------------------------------------------ approval (M4)
    async def approval_request(self, state: MultiState) -> dict[str, Any]:
        pending = await self._pending_changesets(state)
        if pending:
            await self._emit("approval.waiting", {"changeset_ids": pending})
        return {}

    async def approval_wait(self, state: MultiState) -> dict[str, Any]:
        pending = await self._pending_changesets(state)
        if pending:
            interrupt({"changeset_ids": pending})
        ids = [UUID(i) for i in state.get("changeset_ids", [])]
        statuses = {
            str(k): v
            for k, v in (await self.d.store.changeset_statuses(self.d.run.id, ids)).items()
        }
        if ids:
            with telemetry.tracer.start_as_current_span("agent.approval.wait") as span:
                telemetry.set_attrs(
                    span, **{"agent.run_id": self.d.run.id, "agent.changesets": len(ids)}
                )
            for cid, status in statuses.items():
                await self._emit("approval.resolved", {"changeset_id": cid, "status": status})
            await self._set_status("running", "approval")
        return {"decided": statuses}

    async def _pending_changesets(self, state: MultiState) -> list[str]:
        ids = [UUID(i) for i in state.get("changeset_ids", [])]
        statuses = await self.d.store.changeset_statuses(self.d.run.id, ids)
        return [str(i) for i in ids if statuses.get(i) in PENDING_CHANGESET_STATUSES]

    # ------------------------------------------------------------------ final answer
    async def finalize(self, state: MultiState) -> dict[str, Any]:
        evidence = list(state.get("evidence", []))
        order, subtasks = state["order"], state["subtasks"]
        changesets = state.get("changesets", [])
        decided = state.get("decided", {})
        verification = state.get("verification") or {}
        narrative = state.get("final_text") or ""
        cited = list(state.get("cited", []))
        lines: list[str] = []
        note = state.get("draft_note")
        if note or not narrative:
            narrative = "The workflow finished, but the written answer could not be generated."
            cited = []
            if note:
                lines.append(f"(Answer text unavailable: {note}.)")
        counts = {
            s: sum(1 for k in order if subtasks[k]["status"] == s)
            for s in ("done", "failed", "skipped")
        }
        lines.append(
            f"Subtasks: {counts['done']} done, {counts['failed']} failed, "
            f"{counts['skipped']} skipped."
        )
        for k in order:
            if subtasks[k]["status"] in ("failed", "skipped"):
                lines.append(
                    f"- {k} ({subtasks[k]['agent']}): {subtasks[k]['status']} "
                    f"({subtasks[k].get('error_code') or 'unknown'})"
                )
        if verification:
            lines.append(
                f"Verification: {verification.get('verdict')} "
                f"(confidence {verification.get('confidence')})."
            )
        if changesets:
            lines.append("Proposals:")
            for cs in changesets:
                status = decided.get(str(cs["id"]), "awaiting_approval")
                lines.append(
                    f"- {cs['id']} ({cs.get('operation_type')}): {cs.get('summary')} [{status}]"
                )
        if _has_inferred(state.get("outputs", {})):
            lines.append(
                "Relationships marked inferred were extracted automatically; they are not sources."
            )
        if not evidence:
            lines.append(
                "No supporting workspace evidence was retrieved for this request, "
                "so no sources are cited."
            )
        text = (narrative + "\n\n" + "\n".join(lines))[:8000]
        citations = to_citations(evidence, cited)
        await self._emit("summary", {"text": text}, max_string=8000)
        return {"summary": text, "answer": narrative, "citations": citations}

    # ------------------------------------------------------------------ wiring
    @staticmethod
    def after_verify(state: MultiState) -> str:
        verdict = (state.get("verification") or {}).get("verdict")
        return "draft" if verdict == "revise" else "approval_request"

    def compile(
        self, checkpointer: BaseCheckpointSaver[Any]
    ) -> CompiledStateGraph[Any, Any, Any, Any]:
        graph: Any = StateGraph(MultiState)
        for name in (
            "resolve_scope",
            "supervise",
            "dispatch",
            "run_subtask",
            "draft",
            "verify",
            "approval_request",
            "approval_wait",
            "finalize",
        ):
            graph.add_node(name, self._node(name, getattr(self, name)))
        graph.add_edge(START, "resolve_scope")
        graph.add_edge("resolve_scope", "supervise")
        graph.add_edge("supervise", "dispatch")
        graph.add_conditional_edges("dispatch", self.route_after_dispatch, ["run_subtask", "draft"])
        graph.add_edge("run_subtask", "dispatch")
        graph.add_edge("draft", "verify")
        graph.add_conditional_edges(
            "verify", self.after_verify, {"draft": "draft", "approval_request": "approval_request"}
        )
        graph.add_edge("approval_request", "approval_wait")
        graph.add_edge("approval_wait", "finalize")
        graph.add_edge("finalize", END)
        compiled: CompiledStateGraph[Any, Any, Any, Any] = graph.compile(checkpointer=checkpointer)
        return compiled


# ---------------------------------------------------------------------- helpers
def _plan_view(subtasks: dict[str, dict[str, Any]], order: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "index": i,
            "title": f"{subtasks[k]['agent']}: {subtasks[k]['title']}"[:200],
            "tool": None,
            "status": _PLAN_STATUS.get(subtasks[k]["status"], subtasks[k]["status"]),
        }
        for i, k in enumerate(order)
    ]


def _find_same(evidence: list[dict[str, Any]], entry: dict[str, Any]) -> str | None:
    for e in evidence:
        if (
            e.get("page_id") == entry.get("page_id")
            and e.get("block_id") == entry.get("block_id")
            and e.get("excerpt") == entry.get("excerpt")
        ):
            return str(e["ref"])
    return None


def _remap_refs(value: Any, mapping: dict[str, str]) -> tuple[Any, list[str]]:
    """Replace subtask-local evidence labels by global ones (unknown labels dropped)."""
    invalid: list[str] = []

    def walk(v: Any) -> Any:
        if isinstance(v, dict):
            out = {}
            for k, item in v.items():
                if k == "evidence_refs" and isinstance(item, list):
                    out[k] = [mapping[r] for r in item if r in mapping]
                    invalid.extend(r for r in item if r not in mapping)
                else:
                    out[k] = walk(item)
            return out
        if isinstance(v, list):
            return [walk(i) for i in v]
        return v

    return walk(value), invalid


def _prompt_evidence(
    evidence: list[dict[str, Any]], action: Literal["flag", "redact"]
) -> list[dict[str, Any]]:
    """Evidence as shown to a model: excerpts are screened like observations."""
    out = []
    for e in evidence:
        excerpt = str(e.get("excerpt", ""))
        out.append({**e, "excerpt": neutralize(excerpt, screen(excerpt), action)})
    return out


def _has_inferred(outputs: dict[str, Any]) -> bool:
    return any(
        f.get("status") == "inferred"
        for out in outputs.values()
        for f in (out.get("facts") or [])
        if isinstance(f, dict)
    )


def _compact_json(value: Any) -> str:
    text = json.dumps(value, default=str, separators=(",", ":"), ensure_ascii=False)
    return text[: base_prompts.MAX_OBSERVATION_CHARS]
