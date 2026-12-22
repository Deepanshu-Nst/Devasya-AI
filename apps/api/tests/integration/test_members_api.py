"""Membership management on real PostgreSQL with the restricted roles (RLS in force)."""

# ruff: noqa: PT018

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import asyncpg  # type: ignore[import-untyped]
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.conftest import COLLAB_DATABASE_URL, Api, World

pytestmark = pytest.mark.integration


def _members_path(ws: UUID, user: UUID | None = None) -> str:
    return f"/workspaces/{ws}/members" + (f"/{user}" if user else "")


async def _roles(api: Api, actor: Any, ws: UUID) -> dict[str, str]:
    r = await api.get(actor, _members_path(ws))
    assert r.status_code == 200, r.text
    return {m["user_id"]: m["role"] for m in r.json()["items"]}


async def test_owner_lists_members_in_role_order_with_emails(api: Api, world: World) -> None:
    r = await api.get(world.a, _members_path(world.ws_a))
    assert r.status_code == 200
    items = r.json()["items"]
    assert [m["role"] for m in items] == ["owner", "editor", "viewer"]
    assert [m["user_id"] for m in items] == [
        str(world.a.user_id),
        str(world.editor.user_id),
        str(world.viewer.user_id),
    ]
    assert [m["is_current_user"] for m in items] == [True, False, False]
    assert all(m["email"] for m in items)
    assert items[0]["display_name"] == "Alice"


async def test_non_owners_do_not_see_emails(api: Api, world: World) -> None:
    for actor in (world.editor, world.viewer):
        r = await api.get(actor, _members_path(world.ws_a))
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 3
        assert all(m["email"] is None for m in items)
        assert all(m["display_name"] for m in items)  # co-member profile visibility


async def test_member_list_pagination(api: Api, world: World) -> None:
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(5):
        params: dict[str, Any] = {"limit": 1}
        if cursor:
            params["cursor"] = cursor
        r = await api.get(world.a, _members_path(world.ws_a), **params)
        assert r.status_code == 200
        body = r.json()
        seen += [m["user_id"] for m in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert seen == [str(u.user_id) for u in (world.a, world.editor, world.viewer)]
    assert (await api.get(world.a, _members_path(world.ws_a), cursor="garbage")).status_code == 422
    assert (await api.get(world.a, _members_path(world.ws_a), limit=201)).status_code == 422


async def test_owner_changes_roles_and_member_is_updated(api: Api, world: World) -> None:
    r = await api.patch(
        world.a, _members_path(world.ws_a, world.editor.user_id), {"role": "viewer"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (
        body["role"] == "viewer" and body["email"] and body["user_id"] == str(world.editor.user_id)
    )
    assert (await _roles(api, world.a, world.ws_a))[str(world.editor.user_id)] == "viewer"
    # The demoted editor can no longer create pages.
    r = await api.post(world.editor, f"/workspaces/{world.ws_a}/pages", {"title": "x"})
    assert r.status_code == 403
    r = await api.patch(
        world.a, _members_path(world.ws_a, world.editor.user_id), {"role": "editor"}
    )
    assert r.status_code == 200 and r.json()["role"] == "editor"


async def test_body_validation(api: Api, world: World) -> None:
    path = _members_path(world.ws_a, world.editor.user_id)
    for body in ({"role": "owner"}, {"role": "admin"}, {}, {"role": "viewer", "extra": 1}):
        assert (await api.patch(world.a, path, body)).status_code == 422


async def test_editor_and_viewer_cannot_manage(api: Api, world: World) -> None:
    for actor in (world.editor, world.viewer):
        target = _members_path(world.ws_a, world.viewer.user_id)
        assert (await api.patch(actor, target, {"role": "editor"})).status_code == 403
        assert (await api.delete(actor, target)).status_code == 403
    assert (await _roles(api, world.a, world.ws_a))[str(world.viewer.user_id)] == "viewer"


async def test_non_member_gets_404(api: Api, world: World) -> None:
    target = _members_path(world.ws_a, world.viewer.user_id)
    assert (await api.get(world.b, _members_path(world.ws_a))).status_code == 404
    assert (await api.patch(world.b, target, {"role": "editor"})).status_code == 404
    assert (await api.delete(world.b, target)).status_code == 404
    assert (await api.get(world.a, _members_path(uuid4()))).status_code == 404


async def test_unknown_target_is_404(api: Api, world: World) -> None:
    path = _members_path(world.ws_a, uuid4())
    assert (await api.patch(world.a, path, {"role": "viewer"})).status_code == 404
    assert (await api.delete(world.a, path)).status_code == 404


async def test_owner_is_protected_including_self(api: Api, world: World) -> None:
    own = _members_path(world.ws_a, world.a.user_id)
    r = await api.patch(world.a, own, {"role": "editor"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "owner_protected"
    r = await api.delete(world.a, own)
    assert r.status_code == 409 and r.json()["error"]["code"] == "owner_protected"
    assert (await _roles(api, world.a, world.ws_a))[str(world.a.user_id)] == "owner"


async def test_self_promotion_is_impossible(api: Api, world: World, as_user: Any) -> None:
    own = _members_path(world.ws_a, world.viewer.user_id)
    assert (await api.patch(world.viewer, own, {"role": "owner"})).status_code == 422
    assert (await api.patch(world.viewer, own, {"role": "editor"})).status_code == 403
    # Direct SQL as devasya_app with the viewer's RLS context: no row is updatable.
    async with as_user(world.viewer.user_id) as s:
        res = await s.execute(
            text("UPDATE memberships SET role = 'owner' WHERE workspace_id = :w AND user_id = :u"),
            {"w": world.ws_a, "u": world.viewer.user_id},
        )
        assert res.rowcount == 0
    # An owner cannot mint another owner either (WITH CHECK allows editor/viewer only).
    with pytest.raises(DBAPIError) as exc:
        async with as_user(world.a.user_id) as s:
            await s.execute(
                text(
                    "UPDATE memberships SET role = 'owner' WHERE workspace_id = :w AND user_id = :u"
                ),
                {"w": world.ws_a, "u": world.viewer.user_id},
            )
    assert "row-level security" in str(exc.value)
    assert (await _roles(api, world.a, world.ws_a))[str(world.viewer.user_id)] == "viewer"


async def test_last_owner_trigger_rejects_demotion(world: World, as_user: Any) -> None:
    with pytest.raises(DBAPIError) as exc:
        async with as_user(world.a.user_id) as s:
            await s.execute(
                text(
                    "UPDATE memberships SET role = 'editor' "
                    "WHERE workspace_id = :w AND user_id = :u"
                ),
                {"w": world.ws_a, "u": world.a.user_id},
            )
    assert "ck_memberships_last_owner" in str(exc.value) or "owner" in str(exc.value)


async def test_db_constraints_map_to_conflict_codes() -> None:
    from sqlalchemy.exc import DBAPIError as Err

    from devasya_api.db.errors import translate_db_error

    class _CauseError(Exception):
        sqlstate = "23514"

        def __init__(self, name: str) -> None:
            super().__init__(name)
            self.constraint_name = name

    for name, code in (
        ("ck_memberships_last_owner", "last_owner"),
        ("ck_memberships_owner_protected", "owner_protected"),
    ):
        mapped = translate_db_error(Err("stmt", None, _CauseError(name)))
        assert mapped is not None and mapped.code == code and mapped.status_code == 409


async def test_remove_member_revokes_access_immediately(api: Api, world: World) -> None:
    ws = world.ws_a
    page = f"/workspaces/{ws}/pages/{world.root_a['id']}"
    assert (await api.get(world.viewer, f"/workspaces/{ws}")).status_code == 200
    assert (await api.get(world.viewer, page)).status_code == 200
    r = await api.delete(world.a, _members_path(ws, world.viewer.user_id))
    assert r.status_code == 204 and r.content == b""
    assert (await api.get(world.viewer, f"/workspaces/{ws}")).status_code == 404
    assert (await api.get(world.viewer, page)).status_code == 404
    assert (await api.get(world.viewer, _members_path(ws))).status_code == 404
    assert str(world.viewer.user_id) not in await _roles(api, world.a, ws)


async def test_cross_workspace_isolation(api: Api, world: World) -> None:
    # Owner of A has no authority over B's members.
    assert (await api.get(world.a, _members_path(world.ws_b))).status_code == 404
    b_member = _members_path(world.ws_b, world.b.user_id)
    assert (await api.patch(world.a, b_member, {"role": "viewer"})).status_code == 404
    assert (await api.delete(world.a, b_member)).status_code == 404
    # A's workspace id with B's user id (not a member of A) is a plain 404 too.
    assert (
        await api.patch(world.a, _members_path(world.ws_a, world.b.user_id), {"role": "viewer"})
    ).status_code == 404
    assert (await _roles(api, world.b, world.ws_b)) == {str(world.b.user_id): "owner"}


async def _next_notification(
    conn: asyncpg.Connection, queue: asyncio.Queue[dict[str, Any]]
) -> dict[str, Any]:
    return await asyncio.wait_for(queue.get(), timeout=5)


async def test_membership_changes_notify_collab_after_commit(api: Api, world: World) -> None:
    dsn = COLLAB_DATABASE_URL.replace("+asyncpg", "")
    conn = await asyncpg.connect(dsn)
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    try:
        await conn.add_listener(
            "devasya_access", lambda *args: queue.put_nowait(json.loads(args[3]))
        )
        ws = world.ws_a
        r = await api.patch(world.a, _members_path(ws, world.editor.user_id), {"role": "viewer"})
        assert r.status_code == 200
        update = await _next_notification(conn, queue)
        assert update == {
            "type": "membership",
            "op": "update",
            "workspace_id": str(ws),
            "user_id": str(world.editor.user_id),
        }
        # Same role again is not a change: no notification.
        await api.patch(world.a, _members_path(ws, world.editor.user_id), {"role": "viewer"})
        r = await api.delete(world.a, _members_path(ws, world.viewer.user_id))
        assert r.status_code == 204
        delete = await _next_notification(conn, queue)
        assert delete["op"] == "delete" and delete["user_id"] == str(world.viewer.user_id)
        assert queue.empty()
    finally:
        await conn.close()


async def test_member_row_is_the_only_effect_of_removal(
    world: World, api: Api, as_user: Any
) -> None:
    await api.delete(world.a, _members_path(world.ws_a, world.editor.user_id))
    async with as_user(world.editor.user_id) as s:
        rows = (
            await s.execute(
                text("SELECT 1 FROM memberships WHERE workspace_id = :w"), {"w": world.ws_a}
            )
        ).all()
    assert rows == []
