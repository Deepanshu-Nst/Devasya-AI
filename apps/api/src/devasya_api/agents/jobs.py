"""ARQ job and sweeper for agent runs."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any
from uuid import UUID

from devasya_api.agents.queue import AgentQueue
from devasya_api.agents.runtime import AgentRuntime
from devasya_api.agents.store import RunStore

logger = logging.getLogger("devasya_api.agents.jobs")


async def run_agent(ctx: dict[str, Any], run_id: str) -> str:
    """ARQ entry point. Duplicate or stale deliveries are no-ops (the claim is conditional)."""
    runtime: AgentRuntime = ctx["agent_runtime"]
    return await runtime.execute(UUID(run_id))


class AgentSweeper:
    """Re-enqueues runs that nobody is working on.

    Covers: a worker crash (lease expired while ``planning``/``running``), Redis being down
    at creation time (``queued`` too long), a missed resume job after an approval decision,
    cancellation of a run waiting for approval, and a requested retry. Runs whose workers
    crashed too many times become ``failed``.
    """

    def __init__(self, store: RunStore, queue: AgentQueue, *, interval_seconds: float) -> None:
        self._store = store
        self._queue = queue
        self._interval = interval_seconds

    async def sweep_once(self) -> int:
        for run_id, workspace_id, user_id in await self._store.expire_queued():
            payload = {
                "code": "expired",
                "message": (
                    "No worker started this task in time. Start it again if you still need it."
                ),
                "retryable": True,
            }
            await self._store.append_event(run_id, workspace_id, user_id, "error", payload)
            await self._store.append_event(
                run_id, workspace_id, user_id, "status", {"status": "failed"}
            )
        for run_id, workspace_id, user_id in await self._store.fail_exhausted():
            payload = {
                "code": "worker_crashed",
                "message": "The worker stopped repeatedly.",
                "retryable": True,
            }
            await self._store.append_event(run_id, workspace_id, user_id, "error", payload)
            await self._store.append_event(
                run_id, workspace_id, user_id, "status", {"status": "failed"}
            )
        enqueued = 0
        for run_id, attempts in await self._store.sweep_candidates():
            if await self._queue.enqueue(run_id, attempts):
                enqueued += 1
        return enqueued

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.sweep_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the sweeper must survive blips
                logger.warning("agent sweep failed", extra={"error_class": type(exc).__name__})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=self._interval)
