"""Conversations API on real PostgreSQL with RLS: privacy, pagination, deletion."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from tests.integration.conftest import Api, World

pytestmark = pytest.mark.integration


def _path(ws: UUID, conversation_id: UUID | str | None = None) -> str:
    return f"/workspaces/{ws}/conversations" + (f"/{conversation_id}" if conversation_id else "")


async def _create(api: Api, actor: Any, ws: UUID, **body: Any) -> dict[str, Any]:
    r = await api.post(actor, _path(ws), body)
    assert r.status_code == 201, r.text
    created: dict[str, Any] = r.json()
    return created


async def test_create_list_get_delete(api: Api, world: World) -> None:
    created = await _create(api, world.a, world.ws_a, title="  Roadmap  ")
    assert created["title"] == "Roadmap"
    assert set(created) == {"id", "title", "created_at", "updated_at"}

    listed = (await api.get(world.a, _path(world.ws_a))).json()
    assert [c["id"] for c in listed["items"]] == [created["id"]]
    assert listed["next_cursor"] is None

    detail = (await api.get(world.a, _path(world.ws_a, created["id"]))).json()
    assert detail["conversation"]["id"] == created["id"]
    assert detail["messages"] == []

    assert (await api.delete(world.a, _path(world.ws_a, created["id"]))).status_code == 204
    assert (await api.get(world.a, _path(world.ws_a, created["id"]))).status_code == 404
    assert (await api.delete(world.a, _path(world.ws_a, created["id"]))).status_code == 404


async def test_title_is_optional_and_bounded(api: Api, world: World) -> None:
    assert (await _create(api, world.a, world.ws_a))["title"] == ""
    r = await api.post(world.a, _path(world.ws_a), {"title": "x" * 201})
    assert r.status_code == 422
    r = await api.post(world.a, _path(world.ws_a), {"title": "ok", "extra": 1})
    assert r.status_code == 422


async def test_pagination_newest_first(api: Api, world: World) -> None:
    ids = [(await _create(api, world.a, world.ws_a, title=f"c{i}"))["id"] for i in range(3)]
    first = (await api.get(world.a, _path(world.ws_a), limit=2)).json()
    assert [c["id"] for c in first["items"]] == [ids[2], ids[1]]
    assert first["next_cursor"]
    second = (
        await api.get(world.a, _path(world.ws_a), limit=2, cursor=first["next_cursor"])
    ).json()
    assert [c["id"] for c in second["items"]] == [ids[0]]
    assert second["next_cursor"] is None
    assert (await api.get(world.a, _path(world.ws_a), cursor="junk")).status_code == 422
    assert (await api.get(world.a, _path(world.ws_a), limit=101)).status_code == 422


async def test_other_member_cannot_read_or_delete(api: Api, world: World, as_user: Any) -> None:
    mine = await _create(api, world.a, world.ws_a, title="private")
    for other in (world.editor, world.viewer):
        assert (await api.get(other, _path(world.ws_a, mine["id"]))).status_code == 404
        assert (await api.delete(other, _path(world.ws_a, mine["id"]))).status_code == 404
        assert (await api.get(other, _path(world.ws_a))).json()["items"] == []
    # Still there for the creator, and invisible at the SQL level for the other user (RLS).
    assert (await api.get(world.a, _path(world.ws_a, mine["id"]))).status_code == 200
    async with as_user(world.editor.user_id) as s:
        count = (
            await s.execute(
                text("SELECT count(*) FROM conversations WHERE id = :i"), {"i": mine["id"]}
            )
        ).scalar_one()
    assert count == 0


async def test_non_member_gets_404_everywhere(api: Api, world: World) -> None:
    mine = await _create(api, world.a, world.ws_a, title="private")
    assert (await api.get(world.b, _path(world.ws_a))).status_code == 404
    assert (await api.post(world.b, _path(world.ws_a), {})).status_code == 404
    assert (await api.get(world.b, _path(world.ws_a, mine["id"]))).status_code == 404
    # A conversation id used through another workspace path is not found either.
    assert (await api.get(world.a, _path(world.ws_b, mine["id"]))).status_code == 404
    assert (await api.get(world.a, _path(world.ws_a, uuid4()))).status_code == 404


async def test_revoked_member_loses_access(api: Api, world: World) -> None:
    created = await _create(api, world.editor, world.ws_a, title="mine")
    assert (await api.get(world.editor, _path(world.ws_a, created["id"]))).status_code == 200
    r = await api.delete(world.a, f"/workspaces/{world.ws_a}/members/{world.editor.user_id}")
    assert r.status_code == 204, r.text
    assert (await api.get(world.editor, _path(world.ws_a, created["id"]))).status_code == 404
    assert (await api.get(world.editor, _path(world.ws_a))).status_code == 404
    assert (await api.delete(world.editor, _path(world.ws_a, created["id"]))).status_code == 404
    # The owner never saw it.
    assert (await api.get(world.a, _path(world.ws_a, created["id"]))).status_code == 404


async def test_requires_authentication(api: Api, world: World) -> None:
    r = await api.client.get(f"/api/v1{_path(world.ws_a)}")
    assert r.status_code == 401
