"""Transactional outbox writer. The relay and workers live elsewhere (``workers``)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.db.models import OutboxEvent

PAYLOAD_VERSION = 1
AggregateType = Literal["workspace", "page"]

WORKSPACE_CREATED = "workspace.created"
PAGE_CREATED = "page.created"
PAGE_UPDATED = "page.updated"
PAGE_MOVED = "page.moved"
PAGE_ARCHIVED = "page.archived"


def _jsonable(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    return value


async def record_event(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    actor_user_id: UUID,
    aggregate_type: AggregateType,
    aggregate_id: UUID,
    event_type: str,
    payload: Mapping[str, Any],
) -> UUID:
    """Append an outbox event inside the caller's transaction and return its id.

    The payload gets ``"v": 1`` and must contain identifiers only (no titles or content).
    Must be called from a tenant transaction (``app.user_id`` set): the RLS policy requires
    ``actor_user_id`` = current user and an owner/editor membership. The API role cannot
    read the outbox, so the id is generated client side and nothing is selected back.
    """
    body = {**_jsonable(payload), "v": PAYLOAD_VERSION}
    # Fail early and clearly instead of via the database size constraint.
    if len(json.dumps(body).encode()) > 8000:
        raise ValueError("outbox payload too large")
    event_id = uuid4()
    await session.execute(
        insert(OutboxEvent).values(
            id=event_id,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            payload=body,
        )
    )
    return event_id
