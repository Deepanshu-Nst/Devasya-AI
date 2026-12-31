# ruff: noqa: F811  (fixtures imported from the shared harness are redefined as arguments)
"""Direct-SQL tenant isolation of embeddings and indexing status (restricted roles, RLS)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from tests.integration.knowledge_support import (
    KnowledgeEnv,
    block_uuid,
    kenv,  # noqa: F401
    seed_corpus,
)

pytestmark = pytest.mark.integration


async def test_app_role_sees_only_its_own_embeddings(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    async with as_user(c.a.owner.user_id) as s:
        mine = (
            await s.execute(
                text("SELECT count(*) FROM block_embeddings WHERE workspace_id = :w"),
                {"w": c.a.workspace_id},
            )
        ).scalar_one()
        theirs = (
            await s.execute(
                text("SELECT count(*) FROM block_embeddings WHERE workspace_id = :w"),
                {"w": c.b.workspace_id},
            )
        ).scalar_one()
        by_block = (
            await s.execute(
                text("SELECT count(*) FROM block_embeddings WHERE block_id = :b"),
                {"b": block_uuid(c.b.pages["Zebra plans"], "z1")},
            )
        ).scalar_one()
        all_visible = (
            await s.execute(
                text("SELECT count(*) FROM block_embeddings WHERE workspace_id IN (:a, :b)"),
                {"a": c.a.workspace_id, "b": c.b.workspace_id},
            )
        ).scalar_one()
    assert mine == 7  # 4 + 2 + 1 embedded blocks in tenant A's corpus
    assert theirs == 0
    assert by_block == 0
    assert all_visible == mine


async def test_blocks_and_status_of_other_workspaces_are_invisible(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    async with as_user(c.a.owner.user_id) as s:
        for table in ("blocks", "page_index_status"):
            n = (
                await s.execute(
                    text(f"SELECT count(*) FROM {table} WHERE workspace_id = :w"),  # noqa: S608
                    {"w": c.b.workspace_id},
                )
            ).scalar_one()
            assert n == 0, table


async def test_no_context_and_revoked_member_see_nothing(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    async with as_user(None) as s:
        assert (await s.execute(text("SELECT count(*) FROM block_embeddings"))).scalar_one() == 0
    stranger = make_actor("Stranger")
    await kenv.api.bootstrap(stranger)
    async with as_user(stranger.user_id) as s:
        n = (
            await s.execute(
                text("SELECT count(*) FROM block_embeddings WHERE workspace_id = :w"),
                {"w": c.a.workspace_id},
            )
        ).scalar_one()
        assert n == 0


async def test_app_role_cannot_write_or_read_hidden_columns(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    block = block_uuid(c.a.pages["Cooking notes"], "c1")
    statements = [
        "UPDATE block_embeddings SET source_revision = 99",
        "DELETE FROM block_embeddings",
        "SELECT content_hash FROM block_embeddings",
        "SELECT model_name FROM block_embeddings",
        "UPDATE blocks SET text = 'tampered'",
        "DELETE FROM blocks",
        "UPDATE page_index_status SET status = 'indexed'",
    ]
    for statement in statements:
        with pytest.raises(ProgrammingError, match="permission denied"):
            async with as_user(c.a.owner.user_id) as s:
                await s.execute(text(statement))
    async with as_user(c.a.owner.user_id) as s:
        row = (
            await s.execute(text("SELECT text FROM blocks WHERE id = :b"), {"b": block})
        ).scalar_one()
    assert row.startswith("Boil")


async def test_worker_cannot_see_hidden_block_columns_and_collab_cannot_embed(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    async with kenv.worker_sessions() as s:
        with pytest.raises(ProgrammingError, match="permission denied"):
            # 0007 lets the worker read blocks.properties/depth (graph extraction); block
            # positions and the search vector stay hidden.
            await s.execute(text("SELECT position FROM blocks LIMIT 1"))
    async with kenv.collab.connect() as conn:
        with pytest.raises(ProgrammingError, match="permission denied"):
            await conn.execute(text("SELECT count(*) FROM block_embeddings"))
    assert c is not None
