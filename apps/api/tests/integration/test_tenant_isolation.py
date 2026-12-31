"""Tenant isolation proofs against real Postgres as the restricted ``devasya_app`` role.

Each numbered test maps to the isolation matrix in docs/architecture/rls-and-tenant-isolation.md.
"""

# ruff: noqa: E501, PT012, PT018

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from devasya_api.core.config import Settings
from devasya_api.db.rls import set_request_context
from tests.integration.conftest import Api, World

pytestmark = pytest.mark.integration

TENANT_TABLES = (
    "users",
    "workspaces",
    "memberships",
    "pages",
    "page_documents",
    "blocks",
    "outbox_events",
    "outbox_event_receipts",
)


def _sqlstate(exc: DBAPIError) -> str | None:
    cause = getattr(exc.orig, "__cause__", None) or exc.orig
    state = getattr(cause, "sqlstate", None)
    return state if isinstance(state, str) else None


# ---------------------------------------------------------------- 1, 2: owner reads


async def test_01_a_reads_workspace_a(api: Api, world: World, as_user: Any) -> None:
    r = await api.get(world.a, f"/workspaces/{world.ws_a}")
    assert r.status_code == 200
    assert r.json()["role"] == "owner"
    async with as_user(world.a.user_id) as s:
        rows = (
            await s.execute(text("SELECT id FROM workspaces WHERE id = :w"), {"w": world.ws_a})
        ).all()
    assert len(rows) == 1


async def test_02_a_reads_a_pages(api: Api, world: World, as_user: Any) -> None:
    r = await api.get(world.a, f"/workspaces/{world.ws_a}/pages/tree")
    assert r.status_code == 200
    ids = {p["id"] for p in r.json()["items"]}
    assert {world.root_a["id"], world.other_a["id"]} <= ids
    async with as_user(world.a.user_id) as s:
        count = (
            await s.execute(
                text("SELECT count(*) FROM pages WHERE workspace_id = :w"), {"w": world.ws_a}
            )
        ).scalar_one()
    assert count == 3


# ---------------------------------------------------------------- 3, 4, 7: b cannot read


async def test_03_b_cannot_read_workspace_a(api: Api, world: World, as_user: Any) -> None:
    r = await api.get(world.b, f"/workspaces/{world.ws_a}")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    async with as_user(world.b.user_id) as s:
        assert (
            await s.execute(text("SELECT id FROM workspaces WHERE id = :w"), {"w": world.ws_a})
        ).all() == []
        memberships = await s.execute(
            text("SELECT user_id FROM memberships WHERE workspace_id = :w"), {"w": world.ws_a}
        )
        assert memberships.all() == []


async def test_04_b_cannot_read_a_page_documents(world: World, as_user: Any) -> None:
    async with as_user(world.b.user_id) as s:
        rows = await s.execute(
            text("SELECT id FROM page_documents WHERE workspace_id = :w"), {"w": world.ws_a}
        )
        assert rows.all() == []
    async with as_user(world.a.user_id) as s:  # sanity: A does see their own documents
        own = await s.execute(
            text("SELECT id FROM page_documents WHERE workspace_id = :w"), {"w": world.ws_a}
        )
        assert len(own.all()) == 3


async def test_yjs_state_is_unreadable_even_by_the_owner(world: World, as_user: Any) -> None:
    with pytest.raises(ProgrammingError) as err:
        async with as_user(world.a.user_id) as s:
            await s.execute(text("SELECT yjs_state FROM page_documents"))
    assert _sqlstate(err.value) == "42501"


async def test_07_b_cannot_read_a_blocks(world: World, as_user: Any) -> None:
    async with as_user(world.b.user_id) as s:
        rows = await s.execute(text("SELECT id FROM blocks WHERE id = :i"), {"i": world.block_id})
        assert rows.all() == []
    async with as_user(world.a.user_id) as s:
        assert (
            len(
                (
                    await s.execute(
                        text("SELECT id FROM blocks WHERE id = :i"), {"i": world.block_id}
                    )
                ).all()
            )
            == 1
        )


# ---------------------------------------------------------------- 5, 6: b cannot write


async def test_05_b_cannot_modify_or_archive_a_pages(api: Api, world: World, as_user: Any) -> None:
    page = world.root_a["id"]
    path = f"/workspaces/{world.ws_a}/pages/{page}"
    assert (await api.patch(world.b, path, {"title": "pwned"})).status_code == 404
    assert (await api.delete(world.b, path)).status_code == 404
    async with as_user(world.b.user_id) as s:
        upd = await s.execute(
            text("UPDATE pages SET title = 'pwned' WHERE id = :p"), {"p": UUID(page)}
        )
        assert upd.rowcount == 0
        arch = await s.execute(
            text("UPDATE pages SET archived_at = now() WHERE id = :p"), {"p": UUID(page)}
        )
        assert arch.rowcount == 0
    after = await api.get(world.a, path)
    assert after.status_code == 200
    assert after.json()["title"] == "A root"
    assert after.json()["archived_at"] is None


async def test_06_b_cannot_insert_blocks_into_a(world: World, as_user: Any) -> None:
    with pytest.raises(ProgrammingError) as err:
        async with as_user(world.b.user_id) as s:
            await s.execute(
                text(
                    "INSERT INTO blocks (id, workspace_id, page_id, block_type) "
                    "VALUES (:id, :w, :p, 'paragraph')"
                ),
                {"id": uuid4(), "w": world.ws_a, "p": UUID(world.root_a["id"])},
            )
    assert _sqlstate(err.value) == "42501"  # new row violates row-level security policy


# ---------------------------------------------------------------- 8: no context


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_08_no_user_context_sees_no_tenant_rows(
    table: str, world: World, as_user: Any
) -> None:
    if table.startswith("outbox"):
        # Tables the API role cannot read at all are denied by privilege instead.
        with pytest.raises(ProgrammingError) as err:
            async with as_user(None) as s:
                await s.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
        assert _sqlstate(err.value) == "42501"
        return
    async with as_user(None) as s:
        count = (await s.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()  # noqa: S608
    assert count == 0


async def test_08_no_user_context_cannot_write(world: World, as_user: Any) -> None:
    with pytest.raises(ProgrammingError) as err:
        async with as_user(None) as s:
            await s.execute(
                text(
                    "INSERT INTO workspaces (id, name, slug, owner_user_id) VALUES (:i, 'x', :s, :u)"
                ),
                {"i": uuid4(), "s": f"x-{uuid4().hex[:8]}", "u": world.a.user_id},
            )
    assert _sqlstate(err.value) == "42501"


async def test_08_malformed_user_context_fails_closed(world: World, as_user: Any) -> None:
    with pytest.raises(DBAPIError):
        async with as_user(None) as s:
            await s.execute(text("SELECT set_config('app.user_id', 'not-a-uuid', true)"))
            await s.execute(text("SELECT count(*) FROM workspaces"))


# ---------------------------------------------------------------- 9: workspace id swap


async def test_09_changing_workspace_id_in_request_cannot_bypass(
    api: Api, world: World, as_user: Any
) -> None:
    ws = world.ws_a
    assert (await api.get(world.b, f"/workspaces/{ws}/pages/tree")).status_code == 404
    assert (await api.post(world.b, f"/workspaces/{ws}/pages", {"title": "x"})).status_code == 404
    assert (
        await api.get(world.b, f"/workspaces/{ws}/pages/{world.page_b['id']}")
    ).status_code == 404
    # A body can never carry a workspace id.
    r = await api.post(
        world.b, f"/workspaces/{world.ws_b}/pages", {"title": "x", "workspace_id": str(ws)}
    )
    assert r.status_code == 422
    with pytest.raises(ProgrammingError) as err:
        async with as_user(world.b.user_id) as s:
            await s.execute(
                text(
                    "INSERT INTO pages (id, workspace_id, title, position, created_by) "
                    "VALUES (:i, :w, 'x', 1, :u)"
                ),
                {"i": uuid4(), "w": ws, "u": world.b.user_id},
            )
    assert _sqlstate(err.value) == "42501"


async def test_09_workspace_id_hint_setting_is_not_trusted(world: World, as_user: Any) -> None:
    async with as_user(world.b.user_id) as s:
        await s.execute(
            text("SELECT set_config('app.workspace_id', :w, true)"), {"w": str(world.ws_a)}
        )
        rows = await s.execute(
            text("SELECT id FROM pages WHERE workspace_id = :w"), {"w": world.ws_a}
        )
        assert rows.all() == []


# ---------------------------------------------------------------- 10: editor privilege


async def test_10_editor_cannot_grant_self_owner(api: Api, world: World, as_user: Any) -> None:
    async with as_user(world.editor.user_id) as s:
        upd = await s.execute(
            text("UPDATE memberships SET role = 'owner' WHERE workspace_id = :w AND user_id = :u"),
            {"w": world.ws_a, "u": world.editor.user_id},
        )
        assert upd.rowcount == 0
    with pytest.raises(ProgrammingError) as err:
        async with as_user(world.editor.user_id) as s:
            await s.execute(
                text(
                    "INSERT INTO memberships (workspace_id, user_id, role) VALUES (:w, :u, 'owner')"
                ),
                {"w": world.ws_a, "u": uuid4()},
            )
    assert _sqlstate(err.value) == "42501"
    with pytest.raises(ProgrammingError) as err2:
        async with as_user(world.editor.user_id) as s:
            await s.execute(
                text("UPDATE workspaces SET owner_user_id = :u WHERE id = :w"),
                {"w": world.ws_a, "u": world.editor.user_id},
            )
    assert _sqlstate(err2.value) == "42501"  # no column privilege
    # The editor still cannot rename the workspace (owner only): 0 rows.
    async with as_user(world.editor.user_id) as s:
        ren = await s.execute(
            text("UPDATE workspaces SET name = 'mine' WHERE id = :w"), {"w": world.ws_a}
        )
        assert ren.rowcount == 0
    me = await api.get(world.editor, f"/workspaces/{world.ws_a}")
    assert me.json()["role"] == "editor"


async def test_owner_membership_cannot_be_demoted_or_removed(world: World, as_user: Any) -> None:
    for sql in (
        "UPDATE memberships SET role = 'viewer' WHERE workspace_id = :w AND user_id = :u",
        "DELETE FROM memberships WHERE workspace_id = :w AND user_id = :u",
    ):
        with pytest.raises(DBAPIError) as err:
            async with as_user(world.a.user_id) as s:
                await s.execute(text(sql), {"w": world.ws_a, "u": world.a.user_id})
        assert _sqlstate(err.value) == "23514"


# ---------------------------------------------------------------- 11: viewer


async def test_11_viewer_cannot_create_or_modify_pages_http(api: Api, world: World) -> None:
    ws, page = world.ws_a, world.root_a["id"]
    assert (await api.get(world.viewer, f"/workspaces/{ws}/pages/{page}")).json()[
        "can_edit"
    ] is False
    for r in (
        await api.post(world.viewer, f"/workspaces/{ws}/pages", {"title": "x"}),
        await api.patch(world.viewer, f"/workspaces/{ws}/pages/{page}", {"title": "x"}),
        await api.patch(
            world.viewer, f"/workspaces/{ws}/pages/{page}", {"move": {"parent_page_id": None}}
        ),
        await api.delete(world.viewer, f"/workspaces/{ws}/pages/{page}"),
    ):
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "forbidden"


async def test_11_viewer_cannot_create_or_modify_pages_sql(world: World, as_user: Any) -> None:
    with pytest.raises(ProgrammingError) as err:
        async with as_user(world.viewer.user_id) as s:
            await s.execute(
                text(
                    "INSERT INTO pages (id, workspace_id, title, position, created_by) "
                    "VALUES (:i, :w, 'x', 1, :u)"
                ),
                {"i": uuid4(), "w": world.ws_a, "u": world.viewer.user_id},
            )
    assert _sqlstate(err.value) == "42501"
    async with as_user(world.viewer.user_id) as s:
        upd = await s.execute(
            text("UPDATE pages SET title = 'x' WHERE workspace_id = :w"), {"w": world.ws_a}
        )
        assert upd.rowcount == 0
        assert (
            len(
                (
                    await s.execute(
                        text("SELECT id FROM pages WHERE workspace_id = :w"), {"w": world.ws_a}
                    )
                ).all()
            )
            == 3
        )
    with pytest.raises(ProgrammingError):
        async with as_user(world.viewer.user_id) as s:
            await s.execute(
                text("INSERT INTO page_documents (id, workspace_id, page_id) VALUES (:i, :w, :p)"),
                {"i": uuid4(), "w": world.ws_a, "p": UUID(world.root_a["id"])},
            )


# ---------------------------------------------------------------- 12: cross-workspace move


async def test_12_page_cannot_move_to_another_workspace(
    api: Api, world: World, as_user: Any
) -> None:
    second = (await api.post(world.a, "/workspaces", {"name": "Second"})).json()["id"]
    page = UUID(world.root_a["id"])
    with pytest.raises(ProgrammingError) as err:
        async with as_user(world.a.user_id) as s:
            await s.execute(
                text("UPDATE pages SET workspace_id = :to WHERE id = :p"),
                {"to": UUID(second), "p": page},
            )
    assert _sqlstate(err.value) == "42501"  # column privilege: workspace_id is not updatable
    # Composite FK: a parent must live in the same workspace.
    with pytest.raises(DBAPIError) as err2:
        async with as_user(world.a.user_id) as s:
            await s.execute(
                text(
                    "INSERT INTO pages (id, workspace_id, parent_page_id, title, position, created_by) "
                    "VALUES (:i, :to, :parent, 'x', 1, :u)"
                ),
                {"i": uuid4(), "to": UUID(second), "parent": page, "u": world.a.user_id},
            )
    assert _sqlstate(err2.value) == "23503"
    async with as_user(world.a.user_id) as s:  # B's page is invisible to A: 0 rows, never moved
        moved = await s.execute(
            text("UPDATE pages SET parent_page_id = :parent WHERE id = :p"),
            {"parent": page, "p": UUID(world.page_b["id"])},
        )
        assert moved.rowcount == 0
    async with as_user(world.b.user_id) as s:
        row = (
            await s.execute(
                text("SELECT parent_page_id FROM pages WHERE id = :p"),
                {"p": UUID(world.page_b["id"])},
            )
        ).one()
        assert row[0] is None


async def test_12_page_documents_cannot_point_at_other_workspace(
    api: Api, world: World, as_user: Any
) -> None:
    second = (await api.post(world.a, "/workspaces", {"name": "Second"})).json()["id"]
    bare_page = uuid4()  # a page with no document yet, so the unique key cannot fire first
    async with as_user(world.a.user_id) as s:
        await s.execute(
            text(
                "INSERT INTO pages (id, workspace_id, title, position, created_by) "
                "VALUES (:i, :w, 'bare', 1, :u)"
            ),
            {"i": bare_page, "w": world.ws_a, "u": world.a.user_id},
        )
    with pytest.raises(DBAPIError) as err:
        async with as_user(world.a.user_id) as s:
            await s.execute(
                text("INSERT INTO page_documents (id, workspace_id, page_id) VALUES (:i, :w, :p)"),
                {"i": uuid4(), "w": UUID(second), "p": bare_page},
            )
    assert _sqlstate(err.value) == "23503"


# ---------------------------------------------------------------- 13: cycles


async def test_13_page_cannot_become_its_own_ancestor_http(api: Api, world: World) -> None:
    ws = world.ws_a
    root, child = world.root_a["id"], world.child_a["id"]
    grandchild = (await api.create_page(world.a, ws, title="g", parent_page_id=child))["id"]
    path = f"/workspaces/{ws}/pages/{root}"
    for target in (root, child, grandchild):  # itself, direct child, deeper descendant
        r = await api.patch(world.a, path, {"move": {"parent_page_id": target}})
        assert r.status_code == 409, (target, r.text)
        assert r.json()["error"]["code"] == "page_hierarchy_cycle"
        assert "SELECT" not in r.text and "ck_pages" not in r.text
    still = await api.get(world.a, path)
    assert still.json()["parent_page_id"] is None


async def test_13_cycle_rejected_by_database_trigger(world: World, as_user: Any) -> None:
    with pytest.raises(DBAPIError) as err:
        async with as_user(world.a.user_id) as s:
            await s.execute(
                text("UPDATE pages SET parent_page_id = :c WHERE id = :r"),
                {"c": UUID(world.child_a["id"]), "r": UUID(world.root_a["id"])},
            )
    assert _sqlstate(err.value) == "23514"
    cause = err.value.orig.__cause__  # type: ignore[union-attr]
    assert getattr(cause, "constraint_name", None) == "ck_pages_no_cycle"


# ---------------------------------------------------------------- 14: direct UUID access


async def test_14_direct_page_uuid_access_by_non_member(
    api: Api, world: World, as_user: Any
) -> None:
    page = world.root_a["id"]
    for ws in (world.ws_a, world.ws_b):
        r = await api.get(world.b, f"/workspaces/{ws}/pages/{page}")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
    unknown = await api.get(world.b, f"/workspaces/{world.ws_b}/pages/{uuid4()}")
    assert unknown.status_code == 404  # indistinguishable from a page in another tenant
    assert unknown.json()["error"]["message"] == r.json()["error"]["message"]
    async with as_user(world.b.user_id) as s:
        rows = await s.execute(text("SELECT id FROM pages WHERE id = :p"), {"p": UUID(page)})
        assert rows.all() == []


# ---------------------------------------------------------------- 15: pool reuse


async def test_15_pool_reuse_cannot_leak_context(settings: Settings, world: World) -> None:
    engine = create_async_engine(
        settings.database_url.get_secret_value(), pool_size=1, max_overflow=0
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    sql = text("SELECT id FROM workspaces WHERE id = ANY(:ids)")
    ids = [world.ws_a, world.ws_b]
    pids: list[int] = []

    async def seen(user: UUID | None, *, fail: bool = False) -> set[UUID]:
        async with factory() as session, session.begin():
            pids.append((await session.execute(text("SELECT pg_backend_pid()"))).scalar_one())
            if user is not None:
                await set_request_context(session, user)
            found = {r[0] for r in (await session.execute(sql, {"ids": ids})).all()}
            if fail:
                raise RuntimeError("force rollback")
            return found

    try:
        assert await seen(world.a.user_id) == {world.ws_a}
        assert await seen(world.b.user_id) == {world.ws_b}
        assert await seen(None) == set()
        with pytest.raises(RuntimeError):
            await seen(world.a.user_id, fail=True)
        assert await seen(None) == set()
        assert await seen(world.b.user_id) == {world.ws_b}
        async with factory() as session:  # autobegin without context after a context txn
            assert (await session.execute(sql, {"ids": ids})).all() == []
            await session.rollback()
        assert len(set(pids)) == 1, "pool_size=1 must reuse a single connection"
    finally:
        await engine.dispose()


# ---------------------------------------------------------------- meta tests


async def test_meta_every_public_table_has_forced_rls(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')"
                )
            )
        ).all()
    # alembic_version is migration bookkeeping, not tenant data.
    tables = {r[0]: (r[1], r[2]) for r in rows if r[0] != "alembic_version"}
    assert set(TENANT_TABLES) <= set(tables)
    assert all(v == (True, True) for v in tables.values()), tables


async def test_meta_app_role_is_not_owner_superuser_or_bypassrls(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        role = (
            await conn.execute(
                text(
                    "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
        assert role[0] == "devasya_app"
        assert (role[1], role[2], role[3], role[4]) == (False, False, False, False)
        owned = (
            await conn.execute(
                text(
                    "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname IN ('public', 'app_security') "
                    "AND pg_has_role(current_user, c.relowner, 'USAGE')"
                )
            )
        ).all()
        assert owned == []  # not an owner, nor a member of any owner role
        delete_priv = (
            await conn.execute(text("SELECT has_table_privilege(current_user, 'pages', 'DELETE')"))
        ).scalar_one()
        assert delete_priv is False


async def test_meta_policies_name_explicit_roles(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT tablename, policyname, roles FROM pg_policies WHERE schemaname = 'public'"
                )
            )
        ).all()
    assert rows
    for table, name, roles in rows:
        assert "public" not in roles, (table, name)


async def test_meta_unscoped_connection_sees_no_seeded_rows(
    world: World, app_engine: AsyncEngine
) -> None:
    # world fixture seeded data, so the no-context checks above were not vacuous.
    async with app_engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM pages"))).scalar_one() == 0
