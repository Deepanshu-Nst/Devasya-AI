"""The single-agent orchestration graph (workflow ``delegate``).

The M6 multi-agent workflows use the supervisor graph in ``agents.multi.graph``.

``resolve_scope -> plan -> (select_tool -> execute -> validate)* -> approval -> summarize``

* Every node's output is checkpointed (``durability="sync"``) before the next node starts, so
  a worker crash re-runs at most the node that was in flight. Tool calls carry an idempotency
  key ``{run_id}:{step}:{n}``, so a re-run proposal is reused, not duplicated.
* Tools are called only through ``ToolRegistry.invoke`` with ``origin="agent"``.
* The approval step uses ``langgraph.types.interrupt``: the graph stops while changesets
  await a human decision and resumes (from its checkpoint) once they are decided.
* Nodes raise ``AgentRunError`` / ``LimitReachedError`` for run-ending failures; the runtime
  turns them into ``failed`` runs whose checkpoint a user can retry from.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, TypedDict
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.agents import prompts, telemetry
from devasya_api.agents.evidence import extract_evidence, to_citations
from devasya_api.agents.limits import (
    AgentRunError,
    LeaseLostError,
    LimitReachedError,
    Meter,
    RunCancelledError,
)
from devasya_api.agents.llm import AgentLLM, backoff_delay
from devasya_api.agents.store import PENDING_CHANGESET_STATUSES, ClaimedRun, RunStore
from devasya_api.ask.citations import validate_citations
from devasya_api.core.config import Settings
from devasya_api.domain.agents import PlanStep
from devasya_api.domain.roles import Role
from devasya_api.tools.registry import PermissionClass, ToolContext, ToolRegistry, ToolSpec

logger = logging.getLogger("devasya_api.agents.graph")

MAX_RESELECTS = 2
MAX_STORED_OBSERVATIONS = 12
_OBSERVATION_CHARS = prompts.MAX_OBSERVATION_CHARS


class AgentState(TypedDict, total=False):
    """Checkpointed state. JSON-compatible values only."""

    run_id: str
    workspace_id: str
    user_id: str
    role: str
    tools: list[str]
    plan: list[dict[str, Any]]
    cursor: int
    reselects: int
    pending: dict[str, Any] | None
    last: dict[str, Any] | None
    observations: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    changeset_ids: list[str]
    changesets: list[dict[str, Any]]
    decided: dict[str, str]
    usage: dict[str, int]
    summary: str | None
    answer: str | None
    citations: list[dict[str, Any]]


def initial_state(run: ClaimedRun) -> AgentState:
    return {
        "run_id": str(run.id),
        "workspace_id": str(run.workspace_id),
        "user_id": str(run.user_id),
        "usage": {},
    }


@dataclass(slots=True)
class RunDeps:
    """Everything a node needs; built once per execution of a claimed run."""

    run: ClaimedRun
    settings: Settings
    store: RunStore
    registry: ToolRegistry
    app_sessions: async_sessionmaker[AsyncSession]
    tool_services: Mapping[str, Any]
    llm: AgentLLM
    meter: Meter
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    rng: Callable[[], float] = random.random
    last_status: str = field(default="")


class AgentGraph:
    """Builds the compiled graph for one claimed run."""

    def __init__(self, deps: RunDeps) -> None:
        self.d = deps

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

    def _specs(self, state: AgentState) -> dict[str, ToolSpec[Any, Any]]:
        out: dict[str, ToolSpec[Any, Any]] = {}
        for name in state.get("tools", []):
            spec = self.d.registry.get(name)
            if spec is not None:
                out[name] = spec
        return out

    def _node(
        self, name: str, fn: Callable[[AgentState], Awaitable[dict[str, Any]]]
    ) -> Callable[[AgentState], Awaitable[dict[str, Any]]]:
        """Wrap a node: identity guard, cancel/lease/deadline checks, span, progress."""

        async def run(state: AgentState) -> dict[str, Any]:
            run_row = self.d.run
            if state.get("run_id") != str(run_row.id) or state.get("user_id") != str(
                run_row.user_id
            ):
                # A checkpoint that does not belong to this run is never used.
                raise AgentRunError("checkpoint_mismatch", "The run state does not match.")
            control = await self.d.store.control(run_row.id)
            if control is None or control["lease_owner"] != run_row.owner:
                raise LeaseLostError
            if control["cancel_requested_at"] is not None:
                raise RunCancelledError
            self.d.meter.load(state.get("usage"))
            self.d.meter.check_deadline()
            with telemetry.tracer.start_as_current_span(f"agent.node.{name}") as span:
                telemetry.set_attrs(
                    span,
                    **{"agent.run_id": run_row.id, "agent.workspace_id": run_row.workspace_id},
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

    # ------------------------------------------------------------------ nodes
    async def resolve_scope(self, state: AgentState) -> dict[str, Any]:
        role = await self.d.registry.current_role(self._ctx(None))
        if role is None:
            raise AgentRunError("not_found", "Workspace not found.")
        await self._set_status("planning", "resolve_scope")
        specs = self.d.registry.available("agent", Role(role))
        return {"role": role.value, "tools": [s.name for s in specs]}

    async def plan(self, state: AgentState) -> dict[str, Any]:
        specs = self._specs(state)
        max_steps = self.d.meter.limits.max_steps
        allowed = set(specs)

        def check(out: prompts.PlannerOutput) -> None:
            if len(out.steps) > max_steps:
                raise ValueError(f"at most {max_steps} steps are allowed")
            for step in out.steps:
                if step.tool is not None and step.tool not in allowed:
                    raise ValueError(f"unknown tool {step.tool[:60]!r}; use only listed tools")

        out = await self.d.llm.json_call(
            prompts.planner_system(list(specs.values()), max_steps),
            prompts.planner_user(self.d.run.request),
            prompts.PlannerOutput,
            check=check,
        )
        plan = [
            PlanStep(index=i, title=s.title, tool=s.tool).model_dump()
            for i, s in enumerate(out.steps)
        ]
        await self._emit("plan", {"steps": plan})
        await self._set_status("running", "plan")
        return {
            "plan": plan,
            "cursor": 0,
            "reselects": 0,
            "pending": None,
            "last": None,
            "observations": [],
            "evidence": [],
            "changeset_ids": [],
            "changesets": [],
            "decided": {},
        }

    async def select_tool(self, state: AgentState) -> dict[str, Any]:
        self.d.meter.charge_step()
        plan = [dict(p) for p in state["plan"]]
        cursor = state["cursor"]
        step = plan[cursor]
        reselects = state.get("reselects", 0)
        if reselects == 0:
            step["status"] = "running"
            await self._emit("step.started", {"index": step["index"], "title": step["title"]})
        if step["tool"] is None:
            step["status"] = "done"
            await self._emit("step.completed", {"index": step["index"], "outcome": "no_tool"})
            return {"plan": plan, "cursor": cursor + 1, "pending": None, "reselects": 0}
        spec = self._specs(state).get(step["tool"])
        if spec is None:
            raise AgentRunError("tool_unavailable", "A planned tool is no longer available.")

        def check(choice: prompts.ToolChoice) -> None:
            if choice.tool != spec.name:
                raise ValueError(f"use the tool {spec.name!r} for this step")
            # Arguments are validated by the registry (``invalid_arguments``); the validate
            # node then lets the selector try again (bounded) with that feedback.

        feedback = None
        last = state.get("last")
        if reselects and last and not last.get("ok"):
            feedback = f"{last.get('error_code')}: {last.get('message', '')}"
        choice = await self.d.llm.json_call(
            prompts.selector_system(spec),
            prompts.selector_user(
                self.d.run.request, step["title"], state.get("observations", []), feedback
            ),
            prompts.ToolChoice,
            check=check,
        )
        pending = {
            "tool": spec.name,
            "arguments": choice.arguments,
            "step": step["index"],
            "n": reselects,
        }
        return {"plan": plan, "pending": pending}

    async def execute(self, state: AgentState) -> dict[str, Any]:
        pending = state["pending"]
        if pending is None:
            raise AgentRunError("internal_error", "No tool call was selected.")
        spec = self.d.registry.get(pending["tool"])
        if spec is None:
            raise AgentRunError("tool_unavailable", "A planned tool is no longer available.")
        key = f"{self.d.run.id}:{pending['step']}:{pending['n']}"
        ctx = self._ctx(key)
        external = spec.permission in (
            PermissionClass.EXTERNAL_READ,
            PermissionClass.EXTERNAL_WRITE,
        )
        attempt = 0
        while True:
            self.d.meter.charge_tool_call(external=external)
            await self._emit(
                "tool.started",
                {"call_id": key, "tool": spec.name, "permission": spec.permission.value},
            )
            with telemetry.tracer.start_as_current_span("agent.tool") as span:
                result = await self.d.registry.invoke(ctx, spec.name, pending["arguments"])
                telemetry.set_attrs(
                    span,
                    **{
                        "agent.tool": spec.name,
                        "agent.tool.permission": spec.permission.value,
                        "agent.tool.ok": result.ok,
                        "agent.tool.error_code": result.error_code,
                        "agent.tool.duration_ms": result.duration_ms,
                        "agent.tool.attempt": attempt + 1,
                    },
                )
            completed: dict[str, Any] = {
                "call_id": key,
                "tool": spec.name,
                "ok": result.ok,
                "duration_ms": result.duration_ms,
            }
            if result.error_code:
                completed["error_code"] = result.error_code
            if result.changeset_id:
                completed["changeset_id"] = str(result.changeset_id)
            await self._emit("tool.completed", completed)
            # Never retry a tool that is not idempotent, and only retryable failures.
            if result.ok or not (result.retryable and spec.idempotent):
                break
            if attempt >= self.d.meter.limits.max_retries:
                break
            await self.d.sleep(backoff_delay(attempt, rng=self.d.rng()))
            self.d.meter.check_deadline()
            attempt += 1

        update: dict[str, Any] = {"pending": None}
        observations = list(state.get("observations", []))
        if result.ok:
            text = _compact_json(result.output)
            update["evidence"] = extract_evidence(result.output, list(state.get("evidence", [])))
        else:
            text = f"error {result.error_code}: {result.error_message or ''}"
        observations.append({"step": pending["step"], "tool": spec.name, "text": text})
        update["observations"] = observations[-MAX_STORED_OBSERVATIONS:]
        update["last"] = {
            "ok": result.ok,
            "tool": spec.name,
            "error_code": result.error_code,
            "message": (result.error_message or "")[:200],
            "changeset_id": str(result.changeset_id) if result.changeset_id else None,
        }
        if result.ok and result.changeset_id is not None:
            output = result.output or {}
            cid = str(result.changeset_id)
            known = list(state.get("changeset_ids", []))
            if cid not in known:
                known.append(cid)
                changesets = [
                    *state.get("changesets", []),
                    {
                        "id": cid,
                        "operation_type": output.get("operation_type"),
                        "page_id": output.get("page_id"),
                        "summary": str(output.get("summary", ""))[:300],
                    },
                ]
                update["changeset_ids"] = known
                update["changesets"] = changesets
                await self._emit(
                    "changeset.proposed",
                    {
                        "changeset_id": cid,
                        "operation_type": output.get("operation_type"),
                        "page_id": output.get("page_id"),
                        "summary": str(output.get("summary", ""))[:200],
                    },
                )
        return update

    async def validate(self, state: AgentState) -> dict[str, Any]:
        plan = [dict(p) for p in state["plan"]]
        cursor = state["cursor"]
        step = plan[cursor]
        last = state.get("last") or {}
        reselects = state.get("reselects", 0)
        if (
            not last.get("ok")
            and last.get("error_code") == "invalid_arguments"
            and reselects < MAX_RESELECTS
        ):
            return {"reselects": reselects + 1}  # same step, new arguments
        if last.get("ok"):
            step["status"] = "done"
            outcome = "proposed" if last.get("changeset_id") else "ok"
        else:
            step["status"] = "failed"
            outcome = str(last.get("error_code") or "failed")
            step["error_code"] = outcome[:64]  # M9: lets the run report why it failed
        await self._emit("step.completed", {"index": step["index"], "outcome": outcome})
        return {"plan": plan, "cursor": cursor + 1, "reselects": 0, "pending": None}

    async def approval_request(self, state: AgentState) -> dict[str, Any]:
        pending = await self._pending_changesets(state)
        if pending:
            await self._emit("approval.waiting", {"changeset_ids": pending})
        return {}

    async def approval_wait(self, state: AgentState) -> dict[str, Any]:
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

    async def _pending_changesets(self, state: AgentState) -> list[str]:
        ids = [UUID(i) for i in state.get("changeset_ids", [])]
        statuses = await self.d.store.changeset_statuses(self.d.run.id, ids)
        return [str(i) for i in ids if statuses.get(i) in PENDING_CHANGESET_STATUSES]

    async def summarize(self, state: AgentState) -> dict[str, Any]:
        evidence = list(state.get("evidence", []))
        plan = state.get("plan", [])
        changesets = state.get("changesets", [])
        decided = state.get("decided", {})
        valid_refs = {e["ref"] for e in evidence}
        narrative: str
        cited: list[str] = []
        fallback_note = ""
        try:
            out = await self.d.llm.json_call(
                prompts.summarizer_system(),
                prompts.summarizer_user(self.d.run.request, plan, changesets, evidence, decided),
                prompts.SummaryOutput,
            )
            validated = validate_citations(out.text, valid_refs)
            narrative, cited = validated.text, validated.cited
        except LimitReachedError as exc:
            if exc.limit == "timeout":
                raise
            narrative, fallback_note = "", f"limit {exc.limit}"
        except AgentRunError as exc:
            narrative, fallback_note = "", exc.code
        lines = []
        if fallback_note:
            narrative = "The run finished, but the written report could not be generated."
            lines.append(f"(Report text unavailable: {fallback_note}.)")
        counts = {s: sum(1 for p in plan if p.get("status") == s) for s in ("done", "failed")}
        lines.append(
            f"Steps: {counts['done']} done, {counts['failed']} failed, "
            f"{len(plan) - counts['done'] - counts['failed']} not run."
        )
        if changesets:
            lines.append("Proposals:")
            for cs in changesets:
                status = decided.get(str(cs["id"]), "awaiting_approval")
                lines.append(
                    f"- {cs['id']} ({cs.get('operation_type')}): {cs.get('summary')} [{status}]"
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

    # ------------------------------------------------------------------ routing
    @staticmethod
    def after_select(state: AgentState) -> str:
        if state.get("pending") is not None:
            return "execute"
        return "select_tool" if state["cursor"] < len(state["plan"]) else "approval_request"

    @staticmethod
    def after_validate(state: AgentState) -> str:
        return "select_tool" if state["cursor"] < len(state["plan"]) else "approval_request"

    def compile(
        self, checkpointer: BaseCheckpointSaver[Any]
    ) -> CompiledStateGraph[Any, Any, Any, Any]:
        graph: Any = StateGraph(AgentState)
        for name in (
            "resolve_scope",
            "plan",
            "select_tool",
            "execute",
            "validate",
            "approval_request",
            "approval_wait",
            "summarize",
        ):
            graph.add_node(name, self._node(name, getattr(self, name)))
        graph.add_edge(START, "resolve_scope")
        graph.add_edge("resolve_scope", "plan")
        graph.add_edge("plan", "select_tool")
        graph.add_conditional_edges(
            "select_tool",
            self.after_select,
            {
                "execute": "execute",
                "select_tool": "select_tool",
                "approval_request": "approval_request",
            },
        )
        graph.add_edge("execute", "validate")
        graph.add_conditional_edges(
            "validate",
            self.after_validate,
            {"select_tool": "select_tool", "approval_request": "approval_request"},
        )
        graph.add_edge("approval_request", "approval_wait")
        graph.add_edge("approval_wait", "summarize")
        graph.add_edge("summarize", END)
        compiled: CompiledStateGraph[Any, Any, Any, Any] = graph.compile(checkpointer=checkpointer)
        return compiled


def _compact_json(value: Any) -> str:
    import json

    text = json.dumps(value, default=str, separators=(",", ":"), ensure_ascii=False)
    return text[:_OBSERVATION_CHARS]
