"""Enqueue agent jobs on the ARQ queue ``AGENT_QUEUE_NAME``.

Job ids are ``agent:{run_id}:{attempts}``: the same id while a job is queued or running is a
no-op in ARQ, and a duplicate delivery that slips through is a no-op in the database (the
claim is a conditional UPDATE). Redis being down never fails a request: the run stays
``queued`` and the worker's sweeper enqueues it later.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from uuid import UUID

from arq.connections import ArqRedis

logger = logging.getLogger("devasya_api.agents.queue")

JOB_FUNCTION = "run_agent"


class AgentQueue:
    def __init__(self, arq: Any, queue_name: str) -> None:
        self._arq = arq
        self._queue = queue_name

    @classmethod
    def from_redis(cls, redis: Any, queue_name: str) -> AgentQueue:
        """Wrap an existing ``redis.asyncio.Redis`` client (shares its pool, lazy connect)."""
        return cls(ArqRedis(connection_pool=redis.connection_pool), queue_name)

    async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
        """Best effort. Returns ``False`` when Redis is unavailable (sweeper recovers)."""
        return await self._enqueue(run_id, f"agent:{run_id}:{attempts}")

    async def on_run_decided(self, run_id: UUID) -> None:
        """Hook for the changeset service: the last pending changeset of a run was decided
        (``resume_requested_at`` is already committed). The id carries the current second so a
        resume is never swallowed by a finished job's id."""
        await self._enqueue(run_id, f"agent:{run_id}:resume:{int(time.time())}")

    async def _enqueue(self, run_id: UUID, job_id: str) -> bool:
        try:
            await self._arq.enqueue_job(
                JOB_FUNCTION, str(run_id), _job_id=job_id, _queue_name=self._queue
            )
        except Exception as exc:  # noqa: BLE001 - Redis down must not fail the request
            logger.warning(
                "agent job not enqueued; sweeper will pick the run up",
                extra={"run_id": str(run_id), "error_class": type(exc).__name__},
            )
            return False
        return True
