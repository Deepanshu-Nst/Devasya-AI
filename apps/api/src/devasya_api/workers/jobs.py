"""ARQ job: process one outbox event idempotently.

Everything that makes an event "done" happens in one database transaction: the handler's
own writes, the ``(event_id, handler)`` receipt and ``processed_at``. A crash or
cancellation rolls all of it back, leaving the event claimed and reclaimable after the
lease. A duplicate delivery finds the event finished (or the receipt present) and only
acknowledges.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.propagate import extract
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.core.config import Settings
from devasya_api.core.request_context import reset_request_id, set_request_id
from devasya_api.workers import store
from devasya_api.workers.errors import PermanentEventError, sanitize_error
from devasya_api.workers.events import (
    Handler,
    HandlerContext,
    OutboxEvent,
    handler_name,
    validate_event,
)
from devasya_api.workers.indexing import is_indexing_event, record_indexing_failure

logger = logging.getLogger("devasya_api.workers.jobs")
_tracer = trace.get_tracer("devasya_api.workers.jobs")


async def process_outbox_event(
    ctx: dict[str, Any], event_id: str, trace_context: dict[str, str] | None = None
) -> str:
    """Entry point registered with ARQ. Returns an outcome label (never event data)."""
    sessions: async_sessionmaker[AsyncSession] = ctx["session_factory"]
    settings: Settings = ctx["settings"]
    handlers: dict[str, Handler] = ctx["handlers"]
    parsed = UUID(event_id)

    token = set_request_id(f"outbox-{parsed}")
    parent = extract(trace_context) if trace_context else None
    attach = otel_context.attach(parent) if parent is not None else None
    try:
        with _tracer.start_as_current_span("outbox.handle") as span:
            span.set_attribute("outbox.event_id", str(parsed))
            outcome = await _process(sessions, settings, handlers, parsed)
            span.set_attribute("outbox.outcome", outcome)
            return outcome
    finally:
        if attach is not None:
            otel_context.detach(attach)
        reset_request_id(token)


async def _process(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    handlers: dict[str, Handler],
    event_id: UUID,
) -> str:
    # Failure is recorded in a second transaction, after the first rolled back.
    failure: Exception | None = None
    event_type = "unknown"
    attempts = 0
    seen: OutboxEvent | None = None
    try:
        async with sessions() as session, session.begin():
            loaded = await store.load_for_update(session, event_id)
            if loaded is None:
                logger.warning("outbox event not found", extra={"event_id": str(event_id)})
                return "missing"
            event, finished = loaded
            seen = event
            event_type, attempts = event.event_type, event.attempts
            if finished:
                logger.info("duplicate delivery acknowledged", extra={"event_id": str(event_id)})
                return "already_finished"
            name = handler_name(event.event_type)
            if await store.receipt_exists(session, event_id, name):
                # Receipt written but ack missing: acknowledge without re-running the handler.
                await store.mark_processed(session, event_id)
                logger.info("receipt found; acknowledged", extra={"event_id": str(event_id)})
                return "acknowledged_from_receipt"
            payload = validate_event(event)
            handler = handlers.get(event.event_type)
            if handler is None:
                raise PermanentEventError("no handler registered")  # noqa: TRY301
            await handler(HandlerContext(event=event, payload=payload, session=session))
            await store.insert_receipt(session, event_id, name)
            await store.mark_processed(session, event_id)
            return "processed"
    except Exception as exc:  # noqa: BLE001 - every failure is recorded, then retried
        failure = exc

    outcome = await _record_failure(sessions, settings, event_id, event_type, attempts, failure)
    if seen is not None and is_indexing_event(seen):
        await _record_index_status(
            sessions, seen, error=sanitize_error(failure), dead_lettered=outcome == "dead_lettered"
        )
    return outcome


async def _record_index_status(
    sessions: async_sessionmaker[AsyncSession],
    event: OutboxEvent,
    *,
    error: str,
    dead_lettered: bool,
) -> None:
    """Reflect an indexing failure in ``page_index_status`` (best effort, own transaction)."""
    try:
        async with sessions() as session, session.begin():
            await record_indexing_failure(
                session, event, error=error, attempts=event.attempts, dead_lettered=dead_lettered
            )
    except Exception:
        logger.exception("could not record indexing failure", extra={"event_id": str(event.id)})


async def _record_failure(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    event_id: UUID,
    event_type: str,
    attempts: int,
    exc: Exception,
) -> str:
    error = sanitize_error(exc)
    permanent = isinstance(exc, PermanentEventError)
    exhausted = attempts >= settings.outbox_max_attempts
    log_extra = {
        "event_id": str(event_id),
        "event_type": event_type,
        "attempt": attempts,
        "error": error,
    }
    async with sessions() as session, session.begin():
        if permanent or exhausted:
            await store.dead_letter(session, event_id, error=error)
        else:
            delay = store.retry_delay_seconds(
                attempts, settings.outbox_retry_base_seconds, settings.outbox_retry_max_seconds
            )
            await store.schedule_retry(session, event_id, error=error, delay_seconds=delay)
    if permanent or exhausted:
        logger.error("outbox event dead-lettered", extra=log_extra)
        return "dead_lettered"
    logger.warning("outbox event failed; retry scheduled", extra=log_extra)
    return "retry_scheduled"
