"""Event payload validation and failure classification for indexing events."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest

from devasya_api.workers.errors import PermanentEventError
from devasya_api.workers.events import OutboxEvent, default_handlers, validate_event
from devasya_api.workers.indexing import INDEXING_EVENT_TYPES, is_indexing_event


def _event(event_type: str, payload: Any, *, page_id: Any = None) -> OutboxEvent:
    page = page_id or uuid4()
    if isinstance(payload, dict) and "page_id" in payload and payload["page_id"] is None:
        payload = {**payload, "page_id": str(page)}
    return OutboxEvent(uuid4(), uuid4(), "page", page, event_type, payload, 1)


def test_projection_payload_is_validated_strictly() -> None:
    page = uuid4()
    ok = _event(
        "page.projection.updated",
        {"v": 1, "page_id": str(page), "revision": 3, "block_count": 10},
        page_id=page,
    )
    assert validate_event(ok).model_dump()["revision"] == 3
    for bad in (
        {"v": 1, "page_id": str(page), "revision": "3", "block_count": 10},
        {"v": 1, "page_id": str(page), "revision": -1, "block_count": 10},
        {"v": 1, "page_id": str(page), "revision": 1},
        {"v": 1, "page_id": str(page), "revision": 1, "block_count": 1, "text": "leak"},
        {"v": 2, "page_id": str(page), "revision": 1, "block_count": 1},
    ):
        with pytest.raises(PermanentEventError):
            validate_event(_event("page.projection.updated", bad, page_id=page))


def test_index_requested_reason_is_closed_set() -> None:
    page = uuid4()
    for reason in ("rebuild", "model_change"):
        event = _event(
            "page.index.requested", {"v": 1, "page_id": str(page), "reason": reason}, page_id=page
        )
        validate_event(event)
    with pytest.raises(PermanentEventError):
        validate_event(
            _event(
                "page.index.requested", {"v": 1, "page_id": str(page), "reason": "x"}, page_id=page
            )
        )


def test_payload_page_must_match_the_aggregate() -> None:
    event = _event(
        "page.projection.updated",
        {"v": 1, "page_id": str(uuid4()), "revision": 1, "block_count": 1},
    )
    with pytest.raises(PermanentEventError, match="do not match"):
        validate_event(event)


def test_only_title_changes_trigger_indexing_failure_tracking() -> None:
    assert is_indexing_event(_event("page.projection.updated", {}))
    assert is_indexing_event(_event("page.index.requested", {}))
    assert is_indexing_event(_event("page.updated", {"fields": ["title", "icon"]}))
    assert not is_indexing_event(_event("page.updated", {"fields": ["icon"]}))
    assert not is_indexing_event(_event("page.created", {}))
    assert {
        "page.projection.updated",
        "page.index.requested",
        "page.updated",
    } == INDEXING_EVENT_TYPES


def test_registry_covers_every_event_type() -> None:
    handlers = default_handlers(embedder=None)
    assert set(handlers) >= INDEXING_EVENT_TYPES
    assert {"workspace.created", "page.created", "page.moved", "page.archived"} <= set(handlers)
