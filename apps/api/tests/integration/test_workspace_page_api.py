"""HTTP and service level behaviour of the M2 workspace/page API on real Postgres."""

# ruff: noqa: PT012, PT018

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from devasya_api.auth.protocols import Principal
from devasya_api.core.errors import AppError
from devasya_api.db.rls import set_request_context
from devasya_api.domain.schemas import PageCreate
from devasya_api.services import events, pages
from tests.integration.conftest import Actor, Api, World

pytestmark = pytest.mark.integration


def _ids(items: list[dict[str, Any]]) -> list[str]:
    return [i["id"] for i in items]


async def _tree(api: Api, actor: Actor, ws: UUID | str, **params: Any) -> dict[str, Any]:
    r = await api.get(actor, f"/workspaces/{ws}/pages/tree", **params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


# ------------------------------------------------------------------ me / bootstrap


async def test_me_before_bootstrap_is_404_then_bootstrap_is_idempotent(
    api: Api, make_actor: Any
) -> None:
    actor: Actor = make_actor("Newcomer")
    assert (await api.get(actor, "/me")).status_code == 404
    first = await api.bootstrap(actor)
    second = await api.bootstrap(actor)
    assert first["default_workspace_id"] == second["default_workspace_id"]
    assert len(second["workspaces"]) == 1
    ws = second["workspaces"][0]
    assert ws["is_personal"] is True and ws["role"] == "owner"
    assert first["user"]["id"] == str(actor.user_id)
    assert first["user"]["display_name"] == "Newcomer"
    me = (await api.get(actor, "/me")).json()
    assert me["default_workspace_id"] == first["default_workspace_id"]


async def test_concurrent_bootstrap_yields_one_personal_workspace(
    api: Api, make_actor: Any, as_user: Any, outbox: Any
) -> None:
    actor: Actor = make_actor("Racer")
    responses = await asyncio.gather(*(api.post(actor, "/me/bootstrap") for _ in range(8)))
    assert {r.status_code for r in responses} == {200}
    defaults = {r.json()["default_workspace_id"] for r in responses}
    assert len(defaults) == 1
    async with as_user(actor.user_id) as s:
        count = (
            await s.execute(
                text("SELECT count(*) FROM workspaces WHERE owner_user_id = :u AND is_personal"),
                {"u": actor.user_id},
            )
        ).scalar_one()
        members = (
            await s.execute(
                text("SELECT count(*) FROM memberships WHERE user_id = :u"), {"u": actor.user_id}
            )
        ).scalar_one()
    assert (count, members) == (1, 1)
    events_ = await outbox(defaults.pop())
    assert [e["event_type"] for e in events_] == ["workspace.created"]


async def test_workspace_create_list_get_and_pagination(
    api: Api, make_actor: Any, outbox: Any
) -> None:
    actor: Actor = make_actor("Wendy")
    await api.bootstrap(actor)
    created: list[dict[str, Any]] = []
    for name in ("One", "Two", "Three"):
        r = await api.post(actor, "/workspaces", {"name": f"  {name}  "})
        assert r.status_code == 201, r.text
        created.append(r.json())
    assert created[0]["name"] == "One"
    assert created[0]["role"] == "owner" and created[0]["is_personal"] is False
    assert created[0]["slug"].startswith("one-")
    page1 = (await api.get(actor, "/workspaces", limit=2)).json()
    assert len(page1["items"]) == 2 and page1["next_cursor"]
    page2 = (await api.get(actor, "/workspaces", limit=2, cursor=page1["next_cursor"])).json()
    assert len(page2["items"]) == 2 and page2["next_cursor"] is None
    seen = _ids(page1["items"]) + _ids(page2["items"])
    assert len(set(seen)) == 4  # personal + 3
    assert (await api.get(actor, f"/workspaces/{created[1]['id']}")).json()["name"] == "Two"
    ev = await outbox(created[0]["id"])
    assert ev[0]["event_type"] == "workspace.created"
    assert ev[0]["payload"] == {"v": 1, "workspace_id": created[0]["id"], "is_personal": False}


async def test_workspace_validation(api: Api, make_actor: Any) -> None:
    actor: Actor = make_actor()
    for body in (
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 101},
        {},
        {"name": "ok", "owner_user_id": str(uuid4())},
    ):
        assert (await api.post(actor, "/workspaces", body)).status_code == 422
    assert (await api.get(actor, "/workspaces", limit=0)).status_code == 422
    assert (await api.get(actor, "/workspaces", limit=101)).status_code == 422
    r = await api.get(actor, "/workspaces", cursor="garbage")
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


async def test_workspace_list_only_contains_memberships(api: Api, world: World) -> None:
    ids_a = _ids((await api.get(world.a, "/workspaces")).json()["items"])
    ids_b = _ids((await api.get(world.b, "/workspaces")).json()["items"])
    assert str(world.ws_a) in ids_a and str(world.ws_b) not in ids_a
    assert ids_b == [str(world.ws_b)]
    roles = {
        w["id"]: w["role"] for w in (await api.get(world.viewer, "/workspaces")).json()["items"]
    }
    assert roles[str(world.ws_a)] == "viewer"


# ------------------------------------------------------------------ pages


async def test_create_page_detail_shape(api: Api, world: World) -> None:
    page = world.child_a
    assert page["workspace_id"] == str(world.ws_a)
    assert page["parent_page_id"] == world.root_a["id"]
    assert page["document_name"] == f"workspace/{world.ws_a}/page/{page['id']}"
    assert page["can_edit"] is True
    assert page["created_by"] == str(world.a.user_id)
    assert page["archived_at"] is None and page["has_children"] is False
    assert page["ancestors"] == [{"id": world.root_a["id"], "title": "A root", "icon": "📄"}]
    root = (await api.get(world.a, f"/workspaces/{world.ws_a}/pages/{world.root_a['id']}")).json()
    assert root["has_children"] is True and root["ancestors"] == []
    editor_view = (
        await api.get(world.editor, f"/workspaces/{world.ws_a}/pages/{page['id']}")
    ).json()
    assert editor_view["can_edit"] is True
    viewer_view = (
        await api.get(world.viewer, f"/workspaces/{world.ws_a}/pages/{page['id']}")
    ).json()
    assert viewer_view["can_edit"] is False


async def test_editor_can_create_and_modify(api: Api, world: World) -> None:
    page = await api.create_page(world.editor, world.ws_a, title="by editor")
    assert page["created_by"] == str(world.editor.user_id)
    r = await api.patch(
        world.editor, f"/workspaces/{world.ws_a}/pages/{page['id']}", {"title": "renamed"}
    )
    assert r.status_code == 200 and r.json()["title"] == "renamed"
    assert (
        await api.delete(world.editor, f"/workspaces/{world.ws_a}/pages/{page['id']}")
    ).status_code == 204


async def test_deep_ancestors_are_root_first(api: Api, world: World) -> None:
    ws = world.ws_a
    parent = world.child_a
    chain = [world.root_a["id"], world.child_a["id"]]
    for n in range(3):
        parent = await api.create_page(world.a, ws, title=f"d{n}", parent_page_id=parent["id"])
        chain.append(parent["id"])
    assert [a["id"] for a in parent["ancestors"]] == chain[:-1]


async def test_tree_ordering_pagination_and_archived_exclusion(api: Api, make_actor: Any) -> None:
    actor: Actor = make_actor("Tree")
    ws = (await api.bootstrap(actor))["default_workspace_id"]
    created = [(await api.create_page(actor, ws, title=f"p{i}"))["id"] for i in range(5)]
    tree = await _tree(api, actor, ws)
    assert _ids(tree["items"]) == created  # append order == position order
    assert tree["next_cursor"] is None
    collected: list[str] = []
    cursor: str | None = None
    for _ in range(5):
        params: dict[str, Any] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        chunk = await _tree(api, actor, ws, **params)
        collected += _ids(chunk["items"])
        cursor = chunk["next_cursor"]
        if cursor is None:
            break
    assert collected == created
    assert (await api.delete(actor, f"/workspaces/{ws}/pages/{created[0]}")).status_code == 204
    assert _ids((await _tree(api, actor, ws))["items"]) == created[1:]
    assert (await api.get(actor, f"/workspaces/{ws}/pages/tree", limit=201)).status_code == 422
    assert (await api.get(actor, f"/workspaces/{ws}/pages/tree", cursor="@@")).status_code == 422


async def test_tree_children_has_children_flag(api: Api, world: World) -> None:
    root_level = (await _tree(api, world.a, world.ws_a))["items"]
    flags = {p["id"]: p["has_children"] for p in root_level}
    assert flags[world.root_a["id"]] is True and flags[world.other_a["id"]] is False
    children = await _tree(api, world.a, world.ws_a, parent_id=world.root_a["id"])
    assert _ids(children["items"]) == [world.child_a["id"]]
    r = await api.get(world.a, f"/workspaces/{world.ws_a}/pages/tree", parent_id=str(uuid4()))
    assert r.status_code == 404


async def test_insert_after_sibling_and_position_renumbering(api: Api, make_actor: Any) -> None:
    actor: Actor = make_actor("Order")
    ws = (await api.bootstrap(actor))["default_workspace_id"]
    first = (await api.create_page(actor, ws, title="first"))["id"]
    last = (await api.create_page(actor, ws, title="last"))["id"]
    inserted: list[str] = []
    for i in range(14):  # halves the 1024 gap repeatedly, forcing a renumber
        inserted.append(
            (await api.create_page(actor, ws, title=f"n{i}", after_page_id=first))["id"]
        )
    tree = (await _tree(api, actor, ws))["items"]
    assert _ids(tree) == [first, *reversed(inserted), last]
    positions = [p["position"] for p in tree]
    assert positions == sorted(positions) and len(set(positions)) == len(positions)


async def test_move_between_parents_and_before_after(api: Api, world: World, outbox: Any) -> None:
    ws = world.ws_a
    x = await api.create_page(world.a, ws, title="x")
    y = await api.create_page(world.a, ws, title="y")
    base = f"/workspaces/{ws}/pages"
    moved = await api.patch(
        world.a,
        f"{base}/{y['id']}",
        {"move": {"parent_page_id": world.root_a["id"], "before_page_id": world.child_a["id"]}},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["parent_page_id"] == world.root_a["id"]
    kids = await _tree(api, world.a, ws, parent_id=world.root_a["id"])
    assert _ids(kids["items"]) == [y["id"], world.child_a["id"]]
    again = await api.patch(
        world.a,
        f"{base}/{x['id']}",
        {"move": {"parent_page_id": world.root_a["id"], "after_page_id": y["id"]}},
    )
    assert again.status_code == 200
    kids = await _tree(api, world.a, ws, parent_id=world.root_a["id"])
    assert _ids(kids["items"]) == [y["id"], x["id"], world.child_a["id"]]
    to_root = await api.patch(world.a, f"{base}/{x['id']}", {"move": {"parent_page_id": None}})
    assert to_root.json()["parent_page_id"] is None and to_root.json()["ancestors"] == []
    ev = [
        e
        for e in await outbox(ws)
        if e["aggregate_id"] == UUID(x["id"]) and e["event_type"] == "page.moved"
    ]
    assert [e["payload"] for e in ev] == [
        {
            "v": 1,
            "page_id": x["id"],
            "from_parent_page_id": None,
            "to_parent_page_id": world.root_a["id"],
        },
        {
            "v": 1,
            "page_id": x["id"],
            "from_parent_page_id": world.root_a["id"],
            "to_parent_page_id": None,
        },
    ]


async def test_move_validation(api: Api, world: World) -> None:
    ws = world.ws_a
    path = f"/workspaces/{ws}/pages/{world.other_a['id']}"
    bad_sibling = await api.patch(
        world.a,
        path,
        {"move": {"parent_page_id": world.root_a["id"], "after_page_id": world.other_a["id"]}},
    )
    assert bad_sibling.status_code == 422  # not a sibling under that parent
    not_sibling = await api.patch(
        world.a,
        path,
        {"move": {"parent_page_id": world.root_a["id"], "after_page_id": str(uuid4())}},
    )
    assert not_sibling.status_code == 422
    missing_parent = await api.patch(world.a, path, {"move": {"parent_page_id": str(uuid4())}})
    assert missing_parent.status_code == 404
    foreign_parent = await api.patch(
        world.a, path, {"move": {"parent_page_id": world.page_b["id"]}}
    )
    assert foreign_parent.status_code == 404  # B's page is not visible, nor in this workspace
    for body in (
        {},
        {"title": None},
        {"move": None},
        {"workspace_id": str(ws)},
        {"title": "x" * 501},
        {"icon": ""},
    ):
        assert (await api.patch(world.a, path, body)).status_code == 422, body


async def test_rename_icon_and_clear_icon_and_events(api: Api, world: World, outbox: Any) -> None:
    ws = world.ws_a
    page = await api.create_page(world.a, ws, title="Secret title", icon="🔥")
    path = f"/workspaces/{ws}/pages/{page['id']}"
    r = await api.patch(world.a, path, {"title": "Renamed", "icon": None})
    assert r.status_code == 200
    assert r.json()["title"] == "Renamed" and r.json()["icon"] is None
    noop = await api.patch(world.a, path, {"title": "Renamed"})
    assert noop.status_code == 200
    ev = [e for e in await outbox(ws) if e["aggregate_id"] == UUID(page["id"])]
    assert [e["event_type"] for e in ev] == ["page.created", "page.updated"]  # no-op wrote nothing
    assert ev[0]["payload"] == {"v": 1, "page_id": page["id"], "parent_page_id": None}
    assert ev[1]["payload"] == {"v": 1, "page_id": page["id"], "fields": ["title", "icon"]}
    assert all(e["actor_user_id"] == world.a.user_id and e["aggregate_type"] == "page" for e in ev)
    assert "Secret title" not in str(ev) and "Renamed" not in str(ev)


async def test_archive_cascades_and_hides(
    api: Api, world: World, outbox: Any, as_user: Any
) -> None:
    ws = world.ws_a
    parent = await api.create_page(world.a, ws, title="arch")
    kid = await api.create_page(world.a, ws, title="kid", parent_page_id=parent["id"])
    grandkid = await api.create_page(world.a, ws, title="gk", parent_page_id=kid["id"])
    survivor = await api.create_page(world.a, ws, title="survivor")
    base = f"/workspaces/{ws}/pages"
    assert (await api.delete(world.a, f"{base}/{parent['id']}")).status_code == 204
    for gone in (parent, kid, grandkid):
        assert (await api.get(world.a, f"{base}/{gone['id']}")).status_code == 404
        assert (await api.delete(world.a, f"{base}/{gone['id']}")).status_code == 404
        assert (await api.patch(world.a, f"{base}/{gone['id']}", {"title": "x"})).status_code == 404
    assert (await api.get(world.a, f"{base}/{survivor['id']}")).status_code == 200
    assert parent["id"] not in _ids((await _tree(api, world.a, ws))["items"])
    assert (await api.get(world.a, f"{base}/tree", parent_id=parent["id"])).status_code == 404
    # No physical delete: rows remain, archived.
    async with as_user(world.a.user_id) as s:
        rows = (
            await s.execute(
                text("SELECT id, archived_at IS NOT NULL FROM pages WHERE id = ANY(:ids)"),
                {"ids": [UUID(p["id"]) for p in (parent, kid, grandkid, survivor)]},
            )
        ).all()
    assert {str(r[0]): r[1] for r in rows} == {
        parent["id"]: True,
        kid["id"]: True,
        grandkid["id"]: True,
        survivor["id"]: False,
    }
    ev = [e for e in await outbox(ws) if e["event_type"] == "page.archived"]
    assert len(ev) == 1
    assert ev[0]["payload"]["page_id"] == parent["id"]
    assert set(ev[0]["payload"]["archived_page_ids"]) == {parent["id"], kid["id"], grandkid["id"]}
    assert ev[0]["payload"]["v"] == 1
    # Cannot create under or move into an archived parent.
    assert (await api.post(world.a, base, {"parent_page_id": parent["id"]})).status_code == 404
    assert (
        await api.patch(
            world.a, f"{base}/{survivor['id']}", {"move": {"parent_page_id": kid["id"]}}
        )
    ).status_code == 404


async def test_create_page_writes_document_and_outbox_atomically(
    api: Api, world: World, as_user: Any, outbox: Any
) -> None:
    page_id = UUID(world.child_a["id"])
    async with as_user(world.a.user_id) as s:
        doc = (
            await s.execute(
                text("SELECT workspace_id, version FROM page_documents WHERE page_id = :p"),
                {"p": page_id},
            )
        ).one()
    assert (doc[0], doc[1]) == (world.ws_a, 0)
    created = [e for e in await outbox(world.ws_a) if e["aggregate_id"] == page_id]
    assert [e["event_type"] for e in created] == ["page.created"]


# ------------------------------------------------------------------ rollback


async def _counts(as_user: Any, uid: UUID, ws: UUID, outbox: Any) -> tuple[int, int, int]:
    async with as_user(uid) as s:
        pages_n = (
            await s.execute(text("SELECT count(*) FROM pages WHERE workspace_id = :w"), {"w": ws})
        ).scalar_one()
        docs_n = (
            await s.execute(
                text("SELECT count(*) FROM page_documents WHERE workspace_id = :w"), {"w": ws}
            )
        ).scalar_one()
    return pages_n, docs_n, len(await outbox(ws))


async def test_failed_create_leaves_no_page_document_or_event(
    world: World,
    app_engine: AsyncEngine,
    as_user: Any,
    outbox: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await _counts(as_user, world.a.user_id, world.ws_a, outbox)

    async def boom(*_: Any, **__: Any) -> UUID:
        raise RuntimeError("outbox write failed")

    monkeypatch.setattr(events, "record_event", boom)
    factory = async_sessionmaker(app_engine, expire_on_commit=False)
    principal = Principal(user_id=world.a.user_id)
    with pytest.raises(RuntimeError):
        async with factory() as session, session.begin():
            await set_request_context(session, world.a.user_id)
            await pages.create_page(session, principal, world.ws_a, PageCreate(title="never"))
    assert await _counts(as_user, world.a.user_id, world.ws_a, outbox) == before


async def test_failed_create_over_http_leaves_nothing(
    api: Api, world: World, as_user: Any, outbox: Any
) -> None:
    before = await _counts(as_user, world.a.user_id, world.ws_a, outbox)
    r = await api.post(
        world.a, f"/workspaces/{world.ws_a}/pages", {"title": "x", "parent_page_id": str(uuid4())}
    )
    assert r.status_code == 404
    r2 = await api.post(
        world.a, f"/workspaces/{world.ws_a}/pages", {"title": "x", "after_page_id": str(uuid4())}
    )
    assert r2.status_code == 422
    assert await _counts(as_user, world.a.user_id, world.ws_a, outbox) == before


async def test_failed_move_changes_nothing(api: Api, world: World, outbox: Any) -> None:
    path = f"/workspaces/{world.ws_a}/pages/{world.root_a['id']}"
    before_events = len(await outbox(world.ws_a))
    r = await api.patch(
        world.a, path, {"title": "changed", "move": {"parent_page_id": world.child_a["id"]}}
    )
    assert r.status_code == 409
    after = (await api.get(world.a, path)).json()
    assert after["title"] == "A root" and after["parent_page_id"] is None
    assert len(await outbox(world.ws_a)) == before_events


async def test_error_envelope_does_not_leak_sql(api: Api, world: World) -> None:
    r = await api.patch(
        world.a,
        f"/workspaces/{world.ws_a}/pages/{world.root_a['id']}",
        {"move": {"parent_page_id": world.root_a["id"]}},
    )
    assert r.status_code == 409
    err = r.json()["error"]
    assert set(err) == {"code", "message", "request_id", "details"}
    assert "INSERT" not in r.text and "UPDATE" not in r.text and "constraint" not in r.text.lower()


async def test_service_layer_blocks_non_member_before_database_write(
    world: World, app_engine: AsyncEngine
) -> None:
    factory = async_sessionmaker(app_engine, expire_on_commit=False)
    session: AsyncSession
    with pytest.raises(AppError) as err:
        async with factory() as session, session.begin():
            await set_request_context(session, world.b.user_id)
            await pages.create_page(
                session, Principal(user_id=world.b.user_id), world.ws_a, PageCreate(title="x")
            )
    assert err.value.status_code == 404
