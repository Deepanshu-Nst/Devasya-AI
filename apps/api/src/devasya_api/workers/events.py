"""Outbox event payload schemas (contract section 4) and handler registry.

Payloads carry identifiers only. Validation is strict (no coercion, no extra keys) and
payload identifiers must agree with the event row, so a corrupted row cannot be processed.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.config import Settings, get_settings
from devasya_api.knowledge.providers import AsyncEmbedder
from devasya_api.workers.errors import PermanentEventError, describe_validation_error

logger = logging.getLogger("devasya_api.workers.events")


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    v: Literal[1]


class WorkspaceCreated(_Payload):
    workspace_id: UUID
    is_personal: bool


class PageCreated(_Payload):
    page_id: UUID
    parent_page_id: UUID | None


class PageUpdated(_Payload):
    page_id: UUID
    fields: list[Literal["title", "icon"]]


class PageMoved(_Payload):
    page_id: UUID
    from_parent_page_id: UUID | None
    to_parent_page_id: UUID | None


class PageArchived(_Payload):
    page_id: UUID
    archived_page_ids: list[UUID]


class PageProjectionUpdated(_Payload):
    """Produced by collab after projecting the Yjs document into ``blocks`` (M3)."""

    page_id: UUID
    revision: int = Field(ge=0)
    block_count: int = Field(ge=0)


class PageIndexRequested(_Payload):
    """Produced by the reindex command (M3)."""

    page_id: UUID
    reason: Literal["rebuild", "model_change"]


PAYLOAD_MODELS: dict[str, type[_Payload]] = {
    "workspace.created": WorkspaceCreated,
    "page.created": PageCreated,
    "page.updated": PageUpdated,
    "page.moved": PageMoved,
    "page.archived": PageArchived,
    "page.projection.updated": PageProjectionUpdated,
    "page.index.requested": PageIndexRequested,
}


@dataclass(frozen=True, slots=True)
class OutboxEvent:
    """Queue row as seen by the worker role."""

    id: UUID
    workspace_id: UUID
    aggregate_type: str
    aggregate_id: UUID
    event_type: str
    payload: Any
    attempts: int


@dataclass(frozen=True, slots=True)
class HandlerContext:
    """What a handler may use: the event, its validated payload, the open transaction."""

    event: OutboxEvent
    payload: _Payload
    session: AsyncSession


Handler = Callable[[HandlerContext], Awaitable[None]]


def handler_name(event_type: str) -> str:
    """Receipt key for the built-in handler of ``event_type`` (matches the receipt CHECK)."""
    return f"core.{event_type}"


def validate_event(event: OutboxEvent) -> _Payload:
    """Validate type, payload shape and identifier consistency. Raises PermanentEventError."""
    model = PAYLOAD_MODELS.get(event.event_type)
    if model is None:
        raise PermanentEventError("unknown event type")
    raw = event.payload if isinstance(event.payload, str) else json.dumps(event.payload)
    try:
        payload = model.model_validate_json(raw, strict=True)
    except ValidationError as exc:
        # Only field names and error types are kept; pydantic messages echo input values.
        raise PermanentEventError(f"invalid payload: {describe_validation_error(exc)}") from None
    if isinstance(payload, WorkspaceCreated):
        consistent = (
            payload.workspace_id == event.workspace_id
            and event.aggregate_type == "workspace"
            and event.aggregate_id == event.workspace_id
        )
    else:
        page_id = getattr(payload, "page_id", None)
        consistent = event.aggregate_type == "page" and page_id == event.aggregate_id
    if not consistent:
        raise PermanentEventError("payload identifiers do not match the event row")
    return payload


async def log_event(ctx: HandlerContext) -> None:
    """Built-in handler: one structured log line with identifiers only."""
    logger.info(
        "outbox event processed",
        extra={
            "event_id": str(ctx.event.id),
            "event_type": ctx.event.event_type,
            "workspace_id": str(ctx.event.workspace_id),
            "aggregate_id": str(ctx.event.aggregate_id),
            "attempt": ctx.event.attempts,
        },
    )


def default_handlers(
    *, embedder: AsyncEmbedder | None = None, settings: Settings | None = None
) -> dict[str, Handler]:
    """Event type to handler. Indexing events embed pages with ``embedder`` (``None`` when
    the provider is disabled: the event is acknowledged and the page stays pending)."""
    from devasya_api.workers.indexing import make_indexing_handlers  # avoids an import cycle

    handlers: dict[str, Handler] = {event_type: log_event for event_type in PAYLOAD_MODELS}
    handlers.update(make_indexing_handlers(embedder, settings or get_settings()))
    return handlers
