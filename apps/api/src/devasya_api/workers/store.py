"""SQL for the outbox queue, executed as the restricted ``devasya_worker`` role.

Only ``outbox_events`` (select, queue-metadata update) and ``outbox_event_receipts``
(select, insert) are touched. Every function takes a session whose transaction the caller
controls, except where noted.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.workers.errors import MAX_ERROR_LENGTH
from devasya_api.workers.events import OutboxEvent

_UUID_ARRAY = ARRAY(PG_UUID(as_uuid=True))
_LEASE_EXPIRED = "now() - make_interval(secs => CAST(:lease AS double precision))"

_DEAD_LETTER_EXHAUSTED = text(
    f"""
    UPDATE outbox_events
    SET dead_lettered_at = now(), claimed_at = NULL,
        last_error = 'MaxAttemptsExceeded: attempts exhausted without a recorded outcome'
    WHERE processed_at IS NULL AND dead_lettered_at IS NULL
      AND attempts >= :max_attempts
      AND available_at <= now()
      AND (claimed_at IS NULL OR claimed_at < {_LEASE_EXPIRED})
      AND (CAST(:scope AS uuid[]) IS NULL OR workspace_id = ANY(CAST(:scope AS uuid[])))
    """  # noqa: S608 - constant fragment, no user input
).bindparams(bindparam("scope", type_=_UUID_ARRAY))

# One statement: pick claimable rows without blocking on rows other relays hold, then
# stamp the claim. A claim is "stale" once older than the lease (crashed worker).
_CLAIM = text(
    f"""
    WITH due AS (
        SELECT id FROM outbox_events
        WHERE processed_at IS NULL AND dead_lettered_at IS NULL
          AND attempts < :max_attempts
          AND available_at <= now()
          AND (claimed_at IS NULL OR claimed_at < {_LEASE_EXPIRED})
          AND (CAST(:scope AS uuid[]) IS NULL OR workspace_id = ANY(CAST(:scope AS uuid[])))
        ORDER BY available_at, created_at
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    UPDATE outbox_events AS e
    SET claimed_at = now(), attempts = e.attempts + 1
    FROM due WHERE e.id = due.id
    RETURNING e.id
    """  # noqa: S608 - constant fragment, no user input
).bindparams(bindparam("scope", type_=_UUID_ARRAY))

_RELEASE = text(
    """
    UPDATE outbox_events
    SET claimed_at = NULL, attempts = GREATEST(attempts - 1, 0)
    WHERE id = ANY(:ids) AND processed_at IS NULL AND dead_lettered_at IS NULL
    """
).bindparams(bindparam("ids", type_=_UUID_ARRAY))

_LOAD = text(
    """
    SELECT id, workspace_id, aggregate_type, aggregate_id, event_type, payload, attempts,
           processed_at, dead_lettered_at
    FROM outbox_events WHERE id = :id FOR UPDATE
    """
)

_RECEIPT_EXISTS = text(
    "SELECT 1 FROM outbox_event_receipts WHERE event_id = :id AND handler = :handler"
)

_INSERT_RECEIPT = text(
    """
    INSERT INTO outbox_event_receipts (event_id, handler) VALUES (:id, :handler)
    ON CONFLICT (event_id, handler) DO NOTHING
    """
)

_MARK_PROCESSED = text(
    """
    UPDATE outbox_events
    SET processed_at = now(), claimed_at = NULL, last_error = NULL
    WHERE id = :id AND processed_at IS NULL AND dead_lettered_at IS NULL
    """
)

_RETRY = text(
    """
    UPDATE outbox_events
    SET claimed_at = NULL, last_error = :error,
        available_at = now() + make_interval(secs => CAST(:delay AS double precision))
    WHERE id = :id AND processed_at IS NULL AND dead_lettered_at IS NULL
    """
)

_DEAD_LETTER = text(
    """
    UPDATE outbox_events
    SET dead_lettered_at = now(), claimed_at = NULL, last_error = :error
    WHERE id = :id AND processed_at IS NULL AND dead_lettered_at IS NULL
    """
)


def retry_delay_seconds(attempts: int, base: float, cap: float) -> float:
    """Exponential backoff with jitter in [50%, 100%] of ``min(cap, base * 2**(n-1))``."""
    ceiling = min(cap, base * (2 ** max(attempts - 1, 0)))
    return ceiling * random.uniform(0.5, 1.0)  # noqa: S311 - jitter, not security


async def dead_letter_exhausted(
    session: AsyncSession, *, max_attempts: int, lease_seconds: int, scope: Sequence[UUID] | None
) -> int:
    """Dead-letter events whose attempts ran out without an outcome (repeated crashes)."""
    result = await session.execute(
        _DEAD_LETTER_EXHAUSTED,
        {"max_attempts": max_attempts, "lease": float(lease_seconds), "scope": _scope(scope)},
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def claim_batch(
    session: AsyncSession,
    *,
    batch_size: int,
    max_attempts: int,
    lease_seconds: int,
    scope: Sequence[UUID] | None,
) -> list[UUID]:
    """Claim up to ``batch_size`` due events (increments ``attempts``). Caller commits."""
    result = await session.execute(
        _CLAIM,
        {
            "batch": batch_size,
            "max_attempts": max_attempts,
            "lease": float(lease_seconds),
            "scope": _scope(scope),
        },
    )
    return [row[0] for row in result]


async def release_claims(session: AsyncSession, ids: Sequence[UUID]) -> None:
    """Undo a claim for events that were never enqueued (attempt not consumed)."""
    if ids:
        await session.execute(_RELEASE, {"ids": list(ids)})


async def load_for_update(session: AsyncSession, event_id: UUID) -> tuple[OutboxEvent, bool] | None:
    """Lock and load an event. Returns ``(event, finished)`` or ``None`` if it is gone."""
    row = (await session.execute(_LOAD, {"id": event_id})).first()
    if row is None:
        return None
    event = OutboxEvent(
        id=row.id,
        workspace_id=row.workspace_id,
        aggregate_type=row.aggregate_type,
        aggregate_id=row.aggregate_id,
        event_type=row.event_type,
        payload=row.payload,
        attempts=row.attempts,
    )
    return event, row.processed_at is not None or row.dead_lettered_at is not None


async def receipt_exists(session: AsyncSession, event_id: UUID, handler: str) -> bool:
    return (
        await session.execute(_RECEIPT_EXISTS, {"id": event_id, "handler": handler})
    ).first() is not None


async def insert_receipt(session: AsyncSession, event_id: UUID, handler: str) -> None:
    await session.execute(_INSERT_RECEIPT, {"id": event_id, "handler": handler})


async def mark_processed(session: AsyncSession, event_id: UUID) -> None:
    await session.execute(_MARK_PROCESSED, {"id": event_id})


async def schedule_retry(
    session: AsyncSession, event_id: UUID, *, error: str, delay_seconds: float
) -> None:
    await session.execute(
        _RETRY, {"id": event_id, "error": error[:MAX_ERROR_LENGTH], "delay": delay_seconds}
    )


async def dead_letter(session: AsyncSession, event_id: UUID, *, error: str) -> None:
    await session.execute(_DEAD_LETTER, {"id": event_id, "error": error[:MAX_ERROR_LENGTH]})


def _scope(scope: Sequence[UUID] | None) -> list[UUID] | None:
    return None if scope is None else list(scope)
