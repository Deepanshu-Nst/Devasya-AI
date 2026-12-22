"""Executes one claimed run: lease, checkpointed graph, cancellation, timeout, terminal state.

``execute`` is the body of the ARQ job. It never trusts a client-supplied thread id: the
thread comes from the claimed run row, and the checkpointed state must carry the same run and
user ids (the graph nodes re-check this on every step).

Crash recovery needs no special code path. A killed worker leaves a lease that expires; the
sweeper enqueues the run; ``execute`` claims it and ``ainvoke(None)`` continues from the last
checkpoint, so completed nodes are not run again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import random
import socket
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from uuid import UUID, uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.agents import telemetry
from devasya_api.agents.graph import AgentGraph, RunDeps, initial_state
from devasya_api.agents.limits import (
    COUNTERS,
    AgentRunError,
    LeaseLostError,
    LimitReachedError,
    Meter,
    RunCancelledError,
    limits_from_settings,
)
from devasya_api.agents.llm import AgentLLM
from devasya_api.agents.multi.graph import SupervisorGraph
from devasya_api.agents.multi.graph import initial_state as multi_initial_state
from devasya_api.agents.outcome import ALL_STEPS_FAILED, step_outcome
from devasya_api.agents.store import ClaimedRun, RunStore
from devasya_api.agents.tooling import registry_with_external_tools
from devasya_api.core.config import Settings
from devasya_api.core.errors import NotFoundError
from devasya_api.domain.agents import RunLimits
from devasya_api.llm.protocols import LLMProvider
from devasya_api.tools.registry import ToolRegistry

logger = logging.getLogger("devasya_api.agents.runtime")


class _Reason:
    """Why the monitor stopped the graph task (``None``: not stopped by us)."""

    value: str | None = None


def new_owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"


class AgentRuntime:
    def __init__(
        self,
        *,
        settings: Settings,
        store: RunStore,
        app_sessions: async_sessionmaker[AsyncSession],
        registry: ToolRegistry,
        tool_services: Mapping[str, Any],
        llm_provider: LLMProvider | None,
        checkpointer: BaseCheckpointSaver[Any],
        poll_seconds: float = 1.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self.settings = settings
        self.store = store
        self.app_sessions = app_sessions
        self.registry = registry
        self.tool_services = tool_services
        self.llm_provider = llm_provider
        self.checkpointer = checkpointer
        self.poll_seconds = poll_seconds
        self.sleep = sleep
        self.rng = rng

    @property
    def model(self) -> str | None:
        return self.settings.agent_llm_model or self.settings.llm_model

    # ------------------------------------------------------------------ entry point
    async def execute(self, run_id: UUID) -> str:
        """Claim and drive a run. Returns an outcome label (never run data)."""
        owner = new_owner()
        claimed = await self.store.claim(
            run_id, owner, timeout_seconds=self.settings.agent_timeout_seconds
        )
        if claimed is None:
            logger.info("agent job is a no-op", extra={"run_id": str(run_id)})
            return "not_claimed"
        started = time.perf_counter()
        with telemetry.tracer.start_as_current_span("agent.run") as span:
            telemetry.set_attrs(
                span,
                **{
                    "agent.run_id": claimed.id,
                    "agent.workspace_id": claimed.workspace_id,
                    "agent.user_id": claimed.user_id,
                    "agent.source": claimed.source,
                    "agent.attempt": claimed.attempts,
                    "agent.resumed_from": claimed.previous_status,
                },
            )
            outcome, usage, error_code = await self._run(claimed)
            telemetry.set_attrs(
                span,
                **{
                    "agent.outcome": outcome,
                    "agent.error_code": error_code,
                    "agent.duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    **{f"agent.usage.{k}": v for k, v in usage.items()},
                },
            )
        logger.info(
            "agent run attempt finished",
            extra={"run_id": str(run_id), "outcome": outcome, "error_code": error_code},
        )
        return outcome

    # ------------------------------------------------------------------ driving
    def _meter(self, claimed: ClaimedRun) -> Meter:
        try:
            limits = RunLimits.model_validate(claimed.limits)
        except ValueError:
            limits = limits_from_settings(self.settings)
        meter = Meter.new(limits, claimed.deadline_at)
        window = claimed.usage.get("window_start")
        if isinstance(window, dict):
            meter.window_start = {k: int(window.get(k, 0) or 0) for k in COUNTERS}
        meter.load(claimed.usage)
        return meter

    async def _run(self, claimed: ClaimedRun) -> tuple[str, dict[str, int], str | None]:
        meter = self._meter(claimed)
        if claimed.cancel_requested_at is not None:
            return await self._cancelled(claimed, meter)
        provider, model = self.llm_provider, self.model
        if provider is None or model is None:
            return await self._failed(
                claimed,
                meter,
                AgentRunError("agent_not_configured", "The agent is not configured."),
            )
        registry = await registry_with_external_tools(
            self.registry,
            session_factory=self.app_sessions,
            settings=self.settings,
            user_id=claimed.user_id,
            workspace_id=claimed.workspace_id,
        )
        deps = RunDeps(
            run=claimed,
            settings=self.settings,
            store=self.store,
            registry=registry,
            app_sessions=self.app_sessions,
            tool_services=self.tool_services,
            llm=AgentLLM(
                provider,
                model,
                meter,
                max_retries=meter.limits.max_retries,
                sleep=self.sleep,
                rng=self.rng,
            ),
            meter=meter,
            sleep=self.sleep,
            rng=self.rng,
        )
        graph, start_state, recursion_limit = self._graph(claimed, deps, meter)
        config: Any = {
            "configurable": {"thread_id": claimed.thread_id},
            "recursion_limit": recursion_limit,
        }
        reason = _Reason()
        try:
            snapshot = await graph.aget_state(config)
            _check_checkpoint_owner(snapshot.values or {}, claimed)
            graph_input: Any
            if snapshot.created_at is None:
                graph_input = start_state
            elif snapshot.interrupts:
                graph_input = Command(resume={"resumed": True})
            else:
                graph_input = None
            main = asyncio.create_task(graph.ainvoke(graph_input, config, durability="sync"))
            monitor = asyncio.create_task(self._monitor(claimed, main, reason))
            try:
                await main
            finally:
                monitor.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await monitor
            snapshot = await graph.aget_state(config)
        except asyncio.CancelledError:
            if reason.value is None:
                # The worker is shutting down: give the lease back so another worker resumes.
                with contextlib.suppress(Exception):
                    await asyncio.shield(self.store.release(claimed.id, claimed.owner))
                raise
            return await self._stopped(claimed, meter, reason.value)
        except LeaseLostError:
            return "lease_lost", meter.snapshot(), None
        except RunCancelledError:
            return await self._cancelled(claimed, meter)
        except AgentRunError as exc:
            return await self._failed(claimed, meter, exc)
        except Exception as exc:
            logger.exception(
                "agent run crashed",
                extra={"run_id": str(claimed.id), "error_class": type(exc).__name__},
            )
            return await self._failed(
                claimed,
                meter,
                AgentRunError("internal_error", "The agent failed unexpectedly.", retryable=True),
            )
        return await self._after_graph(claimed, meter, snapshot)

    def _graph(
        self, claimed: ClaimedRun, deps: RunDeps, meter: Meter
    ) -> tuple[CompiledStateGraph[Any, Any, Any, Any], Any, int]:
        """The orchestration graph of the run's workflow (``delegate``: the M4 graph)."""
        if claimed.workflow == "delegate":
            return (
                AgentGraph(deps).compile(self.checkpointer),
                initial_state(claimed),
                60 + 8 * meter.limits.max_steps,
            )
        # research / plan_execute / maintenance / complex (an unknown workflow fails the
        # run in ``supervise`` with ``invalid_request``)
        subtasks = self.settings.multi_agent_max_subtasks
        rounds = self.settings.multi_agent_max_verification_rounds
        return (
            SupervisorGraph(deps).compile(self.checkpointer),
            multi_initial_state(claimed),
            60 + 6 * subtasks + 4 * rounds + 4 * meter.limits.max_steps,
        )

    async def _monitor(self, claimed: ClaimedRun, main: asyncio.Task[Any], reason: _Reason) -> None:
        """Lease renewal, cancellation and deadline, checked while the graph runs."""
        last_renew = time.monotonic()
        renew_every = self.store.lease_seconds / 3
        while not main.done():
            await asyncio.sleep(self.poll_seconds)
            try:
                control = await self.store.control(claimed.id)
                if control is None or control["lease_owner"] != claimed.owner:
                    reason.value = "lease"
                elif control["cancel_requested_at"] is not None:
                    reason.value = "cancel"
                elif (
                    control["deadline_at"] is not None
                    and time.time() >= control["deadline_at"].timestamp()
                ):
                    reason.value = "timeout"
                elif time.monotonic() - last_renew >= renew_every:
                    last_renew = time.monotonic()
                    if not (await self.store.renew(claimed.id, claimed.owner))[0]:
                        reason.value = "lease"
            except Exception as exc:  # noqa: BLE001 - a database blip must not kill the run
                logger.warning(
                    "agent monitor check failed", extra={"error_class": type(exc).__name__}
                )
                continue
            if reason.value is not None:
                main.cancel()
                return

    # ------------------------------------------------------------------ outcomes
    async def _stopped(
        self, claimed: ClaimedRun, meter: Meter, why: str
    ) -> tuple[str, dict[str, int], str | None]:
        if why == "lease":
            return "lease_lost", meter.snapshot(), None
        if why == "cancel":
            return await self._cancelled(claimed, meter)
        return await self._failed(claimed, meter, LimitReachedError("timeout"))

    async def _event(self, claimed: ClaimedRun, event_type: str, payload: dict[str, Any]) -> None:
        await self.store.append_event(
            claimed.id,
            claimed.workspace_id,
            claimed.user_id,
            event_type,
            telemetry.sanitize_payload(payload),
        )

    async def _cancelled(
        self, claimed: ClaimedRun, meter: Meter
    ) -> tuple[str, dict[str, int], str | None]:
        usage = meter.snapshot()
        await self._event(claimed, "cancelled", {})
        await self._event(claimed, "status", {"status": "cancelled"})
        if not await self.store.finish(
            claimed.id, claimed.owner, "cancelled", usage=usage, error_code=None
        ):
            return "lease_lost", usage, None
        if claimed.workflow != "delegate":
            await self.store.close_subtasks(claimed.id, "cancelled", "run_cancelled")
        return "cancelled", usage, None

    async def _failed(
        self, claimed: ClaimedRun, meter: Meter, exc: AgentRunError
    ) -> tuple[str, dict[str, int], str | None]:
        usage = meter.snapshot()
        if isinstance(exc, LimitReachedError):
            await self._event(claimed, "limit.reached", {"limit": exc.limit})
        await self._event(
            claimed,
            "error",
            {
                "code": exc.code,
                "message": exc.message,
                "retryable": exc.retryable or _retryable(exc),
            },
        )
        await self._event(claimed, "status", {"status": "failed"})
        if not await self.store.finish(
            claimed.id, claimed.owner, "failed", usage=usage, error_code=exc.code[:64]
        ):
            return "lease_lost", usage, None
        if claimed.workflow != "delegate":
            # running subtasks of a failed run: a retry resumes them from the checkpoint
            await self.store.close_subtasks(claimed.id, "failed", "run_failed")
        return "failed", usage, exc.code

    async def _after_graph(
        self, claimed: ClaimedRun, meter: Meter, snapshot: Any
    ) -> tuple[str, dict[str, int], str | None]:
        values: dict[str, Any] = snapshot.values or {}
        usage: dict[str, int] = dict(values.get("usage") or meter.snapshot())
        if snapshot.interrupts:
            await self._event(claimed, "status", {"status": "waiting_approval"})
            if not await self.store.wait_for_approval(
                claimed.id, claimed.owner, usage=usage, plan=values.get("plan")
            ):
                return "lease_lost", usage, None
            return "waiting_approval", usage, None
        if snapshot.next:
            return await self._failed(
                claimed,
                meter,
                AgentRunError(
                    "internal_error", "The run stopped before it finished.", retryable=True
                ),
            )
        outcome = step_outcome(values)
        result = {
            "citations": values.get("citations", []),
            "changeset_ids": values.get("changeset_ids", []),
            "answer": values.get("answer"),
            **outcome.as_result(),
        }
        if outcome.outcome == "failed":
            # M9: a graph that finished with every step failed did not complete the task.
            # The graph has ended, so a retry could not redo the steps: not retryable.
            await self._event(
                claimed,
                "error",
                {
                    "code": ALL_STEPS_FAILED,
                    "message": outcome.failure_message(),
                    "retryable": False,
                    "step_errors": list(dict.fromkeys(outcome.error_codes))[:10],
                },
            )
            await self._event(claimed, "status", {"status": "failed"})
            if not await self.store.finish(
                claimed.id,
                claimed.owner,
                "failed",
                summary=values.get("summary"),
                result=result,
                usage=usage,
                error_code=ALL_STEPS_FAILED,
            ):
                return "lease_lost", usage, None
            return "failed", usage, ALL_STEPS_FAILED
        await self._event(claimed, "status", {"status": "completed"})
        if not await self.store.finish(
            claimed.id,
            claimed.owner,
            "completed",
            summary=values.get("summary"),
            result=result,
            usage=usage,
            error_code=None,
        ):
            return "lease_lost", usage, None
        return "completed", usage, None

    # ------------------------------------------------------------------ ownership-checked read
    async def load_state(self, run_id: UUID, user_id: UUID) -> dict[str, Any]:
        """Checkpointed state of a run, but only for the user who owns the run row.

        The thread id comes from the run row, never from the caller; a run that is not
        owned by ``user_id`` looks exactly like a missing run.
        """
        control = await self.store.control(run_id)
        if control is None or control["user_id"] != user_id:
            raise NotFoundError("Run not found.")
        saved = await self.checkpointer.aget_tuple(
            {"configurable": {"thread_id": control["thread_id"]}}
        )
        if saved is None:
            return {}
        values: dict[str, Any] = saved.checkpoint.get("channel_values", {})
        return values


def _check_checkpoint_owner(values: dict[str, Any], claimed: ClaimedRun) -> None:
    """A checkpoint is used only if its state names this run and this user."""
    if values and (
        values.get("run_id") != str(claimed.id) or values.get("user_id") != str(claimed.user_id)
    ):
        raise AgentRunError("checkpoint_mismatch", "The run state does not match.")


def _retryable(exc: AgentRunError) -> bool:
    return exc.code in {"llm_unavailable", "llm_timeout", "llm_rate_limited", "internal_error"}
