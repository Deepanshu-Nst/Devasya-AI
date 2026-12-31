"""G2: the voice access watcher ends sessions of members who lost access."""

from __future__ import annotations

import asyncio
import json
from uuid import UUID, uuid4

from devasya_api.voice.access import (
    REVOKED_REASON,
    VoiceAccessWatcher,
    VoiceSessionRegistry,
    asyncpg_dsn,
    parse_event,
)


class FakeSession:
    def __init__(self, workspace_id: UUID, user_id: UUID) -> None:
        self.workspace_id = workspace_id
        self.user_id = user_id
        self.reasons: list[str] = []

    async def revoke(self, reason: str) -> None:
        self.reasons.append(reason)


def _event(op: str, ws: UUID, user: UUID) -> str:
    return json.dumps(
        {"type": "membership", "op": op, "workspace_id": str(ws), "user_id": str(user)}
    )


def _watcher(registry: VoiceSessionRegistry, members: set[tuple[UUID, UUID]]) -> VoiceAccessWatcher:
    async def is_member(ws: UUID, user: UUID) -> bool:
        return (ws, user) in members

    return VoiceAccessWatcher(registry, "postgresql://unused", is_member)


async def test_delete_event_revokes_only_that_member_in_that_workspace() -> None:
    ws, other_ws, user, other = uuid4(), uuid4(), uuid4(), uuid4()
    registry = VoiceSessionRegistry()
    target, same_user_elsewhere, colleague = (
        FakeSession(ws, user),
        FakeSession(other_ws, user),
        FakeSession(ws, other),
    )
    for s in (target, same_user_elsewhere, colleague):
        registry.add(s)
    watcher = _watcher(registry, set())
    watcher.on_notification(_event("delete", ws, user))
    await registry.drain()
    assert target.reasons == [REVOKED_REASON]
    assert same_user_elsewhere.reasons == []
    assert colleague.reasons == []
    assert registry.count() == 2


async def test_update_event_rechecks_and_keeps_a_member() -> None:
    ws, user = uuid4(), uuid4()
    registry = VoiceSessionRegistry()
    session = FakeSession(ws, user)
    registry.add(session)
    watcher = _watcher(registry, {(ws, user)})
    watcher.on_notification(_event("update", ws, user))
    await asyncio.sleep(0)
    await asyncio.gather(*watcher._pending)
    assert session.reasons == []


async def test_unparseable_payload_rechecks_every_session() -> None:
    ws, kept, gone = uuid4(), uuid4(), uuid4()
    registry = VoiceSessionRegistry()
    a, b = FakeSession(ws, kept), FakeSession(ws, gone)
    registry.add(a)
    registry.add(b)
    watcher = _watcher(registry, {(ws, kept)})
    watcher.on_notification("not json")
    await asyncio.gather(*watcher._pending)
    await registry.drain()
    assert a.reasons == []
    assert b.reasons == [REVOKED_REASON]


async def test_page_events_are_ignored_and_failed_checks_keep_sessions() -> None:
    ws, user = uuid4(), uuid4()
    registry = VoiceSessionRegistry()
    session = FakeSession(ws, user)
    registry.add(session)

    async def broken(_ws: UUID, _user: UUID) -> bool:
        raise OSError

    watcher = VoiceAccessWatcher(registry, "postgresql://unused", broken)
    watcher.on_notification(
        json.dumps({"type": "page", "op": "archived", "workspace_id": str(ws), "page_id": str(ws)})
    )
    assert not watcher._pending
    await watcher.recheck()
    assert session.reasons == []


def test_parse_event_and_dsn() -> None:
    ws, user = uuid4(), uuid4()
    assert parse_event(_event("delete", ws, user)) == {
        "op": "delete",
        "workspace_id": ws,
        "user_id": user,
    }
    assert parse_event(_event("insert", ws, user)) is None
    assert parse_event(None) is None
    assert parse_event('{"type":"membership","op":"delete","workspace_id":"x"}') is None
    assert asyncpg_dsn("postgresql+asyncpg://u:p@h/db") == "postgresql://u:p@h/db"
