"""Outbox relay: claims committed events and enqueues one ARQ job per event.

Delivery is at-least-once. The job id ``outbox:<event_id>`` is deterministic so ARQ drops
duplicate enqueues while a job is queued or running. That is an optimisation only; the
guarantee is the receipt row written by the job (see ``jobs.py``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from arq.connections import ArqRedis
from opentelemetry import trace
from opentelemetry.propagate import inject
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.core.config import Settings
from devasya_api.workers import store

logger = logging.getLogger("devasya_api.workers.relay")
_tracer = trace.get_tracer("devasya_api.workers.relay")

JOB_NAME = "process_outbox_event"
_MAX_IDLE_BACKOFF_SECONDS = 30.0


def job_id_for(event_id: UUID) -> str:
    """Deterministic ARQ job id for an outbox event."""
    return f"outbox:{event_id}"


class RelayUnavailableError(Exception):
    """Redis could not accept jobs. Claims were released; nothing was marked processed."""


@dataclass(slots=True)
class RelayHealth:
    """Observable relay state, used for worker readiness."""

    last_success_monotonic: float | None = None
    consecutive_failures: int = 0
    last_error: str | None = None

    @property
    def healthy(self) -> bool:
        return self.consecutive_failures == 0


class OutboxRelay:
    """Polls the outbox and enqueues jobs. ``scope`` restricts claims to given workspaces
    (used by tests and by sharded deployments); ``None`` claims every workspace."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        redis: ArqRedis,
        settings: Settings,
        *,
        scope: Sequence[UUID] | None = None,
    ) -> None:
        self._sessions = session_factory
        self._redis = redis
        self._settings = settings
        self._scope = scope
        self.health = RelayHealth()

    async def poll_once(self) -> int:
        """Claim a batch and enqueue it. Returns the number of events handed to ARQ."""
        with _tracer.start_as_current_span("outbox.relay.poll") as span:
            claimed = await self._claim()
            span.set_attribute("outbox.claimed", len(claimed))
            if not claimed:
                return 0
            enqueued = await self._enqueue(claimed)
            span.set_attribute("outbox.enqueued", enqueued)
            return enqueued

    async def _claim(self) -> list[UUID]:
        s = self._settings
        async with self._sessions() as session, session.begin():
            dead = await store.dead_letter_exhausted(
                session,
                max_attempts=s.outbox_max_attempts,
                lease_seconds=s.outbox_claim_timeout_seconds,
                scope=self._scope,
            )
            if dead:
                logger.error("dead-lettered exhausted events", extra={"count": dead})
            return await store.claim_batch(
                session,
                batch_size=s.outbox_batch_size,
                max_attempts=s.outbox_max_attempts,
                lease_seconds=s.outbox_claim_timeout_seconds,
                scope=self._scope,
            )

    async def _enqueue(self, claimed: list[UUID]) -> int:
        enqueued = 0
        carrier: dict[str, str] = {}
        inject(carrier)
        for index, event_id in enumerate(claimed):
            try:
                await self._redis.enqueue_job(
                    JOB_NAME,
                    str(event_id),
                    carrier or None,
                    _job_id=job_id_for(event_id),
                    _queue_name=self._settings.arq_queue_name,
                )
            except (RedisError, OSError) as exc:
                # Give back every claim that was not handed to ARQ so another poll (or relay)
                # can pick the events up as soon as Redis returns.
                async with self._sessions() as session, session.begin():
                    await store.release_claims(session, claimed[index:])
                raise RelayUnavailableError(type(exc).__name__) from exc
            # ``None`` means ARQ already holds this job id (queued or running): the claim
            # lease protects it, and the job's receipt check makes a late duplicate harmless.
            enqueued += 1
        return enqueued

    async def run(self, stop: asyncio.Event) -> None:
        """Poll until ``stop`` is set. Failures back off exponentially; the loop never exits
        on its own because an unreachable Redis or database is expected to recover."""
        interval = self._settings.outbox_poll_interval_seconds
        while not stop.is_set():
            delay = interval
            try:
                enqueued = await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the loop must survive any poll failure
                self.health.consecutive_failures += 1
                self.health.last_error = type(exc).__name__
                delay = min(
                    _MAX_IDLE_BACKOFF_SECONDS,
                    interval * 2 ** min(self.health.consecutive_failures, 8),
                ) * random.uniform(0.75, 1.0)  # noqa: S311
                logger.error(  # noqa: TRY400 - class name only, no traceback with values
                    "outbox relay poll failed; backing off",
                    extra={
                        "error_class": type(exc).__name__,
                        "consecutive_failures": self.health.consecutive_failures,
                        "retry_in_seconds": round(delay, 2),
                    },
                )
            else:
                self.health.consecutive_failures = 0
                self.health.last_error = None
                self.health.last_success_monotonic = time.monotonic()
                if enqueued >= self._settings.outbox_batch_size:
                    delay = 0  # backlog: poll again immediately
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=delay)
