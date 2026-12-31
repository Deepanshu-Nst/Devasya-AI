# ruff: noqa: F811  (fixtures imported from the shared harness are redefined as arguments)
"""Hybrid retrieval service on real Postgres (restricted roles, RLS, no mocks)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine

from devasya_api.core.errors import (
    InvalidPageFilterError,
    NotFoundError,
    RetrievalTimeoutError,
    SemanticSearchUnavailableError,
)
from devasya_api.knowledge.hashing import HashEmbedder
from devasya_api.knowledge.providers import AsyncEmbedder, EmbedderInfo
from devasya_api.retrieval import retrieve
from devasya_api.retrieval.service import InvalidQueryError
from tests.integration.knowledge_support import (
    Corpus,
    KnowledgeEnv,
    block_uuid,
    fake_reranker,
    kenv,  # noqa: F401
    seed_corpus,
)

pytestmark = pytest.mark.integration


async def run(kenv: KnowledgeEnv, as_user: Any, c: Corpus, query: str, **kw: Any) -> Any:
    kw.setdefault("embedder", kenv.embedder)
    kw.setdefault("top_k", 10)
    async with as_user(c.a.owner.user_id) as session:
        return await retrieve(
            session,
            user_id=c.a.owner.user_id,
            workspace_id=c.a.workspace_id,
            query=query,
            settings=kenv.settings,
            **kw,
        )


def ids(result: Any) -> list[UUID]:
    return [r.block_id for r in result.results]


async def test_lexical_ranking_and_diagnostics(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    page = c.a.pages["Search architecture"]
    result = await run(kenv, as_user, c, "reciprocal rank fusion", mode="lexical")
    assert result.results[0].block_id == block_uuid(page, "s1")
    top = result.results[0]
    assert top.lexical_rank == 1
    assert top.semantic_rank is None
    assert top.rank == 1
    assert top.heading_path == ["Hybrid retrieval"]
    assert top.page_title == "Search architecture"
    assert not result.semantic_available
    assert not result.reranked
    assert result.semantic_candidates == 0
    assert set(result.timings_ms) == {"lexical", "semantic", "embed_query", "rerank", "total"}
    assert [r.rank for r in result.results] == list(range(1, len(result.results) + 1))


async def test_stop_word_only_and_odd_queries_return_empty_not_errors(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    for query in ("the of and", '"unbalanced quote', "!!! ???", "-", "a OR"):
        result = await run(kenv, as_user, c, query, mode="lexical")
        assert result.results == [] or all(r.lexical_rank for r in result.results)
    assert (await run(kenv, as_user, c, "the of and", mode="lexical")).results == []


async def test_page_title_match_surfaces_the_page(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    result = await run(kenv, as_user, c, "cooking", mode="lexical")
    assert result.results
    assert {r.page_id for r in result.results} == {c.a.pages["Cooking notes"]}
    # The page is represented by its first non-empty block.
    assert result.results[0].block_id == block_uuid(c.a.pages["Cooking notes"], "c1")


async def test_semantic_ranking(kenv: KnowledgeEnv, make_actor: Any, as_user: Any) -> None:
    c = await seed_corpus(kenv, make_actor)
    result = await run(kenv, as_user, c, "tomato sauce garlic basil", mode="semantic")
    assert result.semantic_available
    assert result.results[0].block_id == block_uuid(c.a.pages["Cooking notes"], "c2")
    assert result.results[0].semantic_rank == 1
    assert result.results[0].lexical_rank is None
    assert result.lexical_candidates == 0
    assert result.timings_ms["embed_query"] >= 0


async def test_hybrid_fuses_both_rankings(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    page = c.a.pages["Search architecture"]
    result = await run(kenv, as_user, c, "rank fusion lexical vector ranking")
    top = result.results[0]
    assert top.block_id == block_uuid(page, "s1")
    assert top.lexical_rank is not None
    assert top.semantic_rank is not None
    assert top.rrf_score == pytest.approx(
        1 / (60 + top.lexical_rank) + 1 / (60 + top.semantic_rank)
    )
    scores = [r.rrf_score for r in result.results]
    assert scores == sorted(scores, reverse=True)
    assert result.fused_candidates >= len(result.results)
    # Deterministic: the same query yields the same order.
    again = await run(kenv, as_user, c, "rank fusion lexical vector ranking")
    assert ids(again) == ids(result)


async def test_rerank_reorders_the_top_candidates(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    page = c.a.pages["Search architecture"]
    query = "rank fusion lexical vector ranking"
    plain = await run(kenv, as_user, c, query, rerank=False)
    assert plain.results[0].block_id == block_uuid(page, "s1")
    assert not plain.reranked

    reranker = fake_reranker(["cross encoder"])
    result = await run(kenv, as_user, c, query, reranker=reranker)
    assert result.reranked
    assert result.results[0].block_id == block_uuid(page, "s2")
    assert result.results[0].rerank_score == 1.0  # the keyword appears in the passage
    assert result.timings_ms["rerank"] >= 0
    assert [r.rank for r in result.results] == list(range(1, len(result.results) + 1))

    # rerank=False skips the stage even when a reranker is configured.
    skipped = await run(kenv, as_user, c, query, reranker=reranker, rerank=False)
    assert not skipped.reranked
    assert ids(skipped) == ids(plain)
    assert all(r.rerank_score is None for r in skipped.results)


async def test_reranker_failure_keeps_fused_order(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    reranker = fake_reranker(["x"])

    def boom(query: str, passages: Sequence[str]) -> list[float]:
        raise RuntimeError("scoring failed")

    reranker._inner.score = boom  # type: ignore[method-assign]
    result = await run(kenv, as_user, c, "reciprocal rank fusion", reranker=reranker)
    assert not result.reranked
    assert result.results


async def test_hybrid_degrades_without_embedder_and_semantic_mode_fails(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    result = await run(kenv, as_user, c, "reciprocal rank fusion", embedder=None, mode="hybrid")
    assert not result.semantic_available
    assert result.results[0].semantic_rank is None
    with pytest.raises(SemanticSearchUnavailableError):
        await run(kenv, as_user, c, "reciprocal rank fusion", embedder=None, mode="semantic")


async def test_embedder_failure_degrades_hybrid_but_fails_semantic(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)

    class Wrong(HashEmbedder):
        def __init__(self) -> None:
            super().__init__(dimensions=5)

    bad = AsyncEmbedder(Wrong(), EmbedderInfo("hash-test-double@v1", "h", "v1", 384))
    degraded = await run(kenv, as_user, c, "reciprocal rank fusion", embedder=bad)
    assert not degraded.semantic_available
    assert degraded.results
    with pytest.raises(SemanticSearchUnavailableError):
        await run(kenv, as_user, c, "reciprocal rank fusion", embedder=bad, mode="semantic")


async def test_page_ids_filter_is_applied_in_sql_and_validated(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    cooking = c.a.pages["Cooking notes"]
    result = await run(kenv, as_user, c, "tomato sauce", page_ids=[cooking])
    assert result.results
    assert {r.page_id for r in result.results} == {cooking}
    # Unknown, other-workspace and archived pages are all rejected the same way.
    for bad in (uuid4(), c.b.pages["Zebra plans"]):
        with pytest.raises(InvalidPageFilterError):
            await run(kenv, as_user, c, "tomato", page_ids=[cooking, bad])
    await kenv.archive_page(c.a, "Budget")
    with pytest.raises(InvalidPageFilterError):
        await run(kenv, as_user, c, "budget", page_ids=[c.a.pages["Budget"]])


async def test_archived_pages_are_excluded_everywhere(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    assert await run(kenv, as_user, c, "quarterly budget review")
    await kenv.archive_page(c.a, "Budget")
    for mode in ("lexical", "semantic", "hybrid"):
        result = await run(kenv, as_user, c, "quarterly budget review march", mode=mode)
        assert c.a.pages["Budget"] not in {r.page_id for r in result.results}, mode
    title = await run(kenv, as_user, c, "budget", mode="lexical")
    assert c.a.pages["Budget"] not in {r.page_id for r in title.results}


async def test_stale_and_foreign_model_embeddings_are_not_used(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    page = c.a.pages["Cooking notes"]
    query = "tomato sauce garlic basil"
    assert block_uuid(page, "c2") in ids(await run(kenv, as_user, c, query, mode="semantic"))
    # The projection moves on without re-indexing: the embedding no longer matches.
    async with kenv.collab.begin() as conn:
        await conn.execute(
            text("UPDATE blocks SET source_revision = 50 WHERE id = :b"),
            {"b": block_uuid(page, "c2")},
        )
    assert block_uuid(page, "c2") not in ids(await run(kenv, as_user, c, query, mode="semantic"))
    # Vectors of another model key are never compared.
    async with kenv.worker_sessions() as s, s.begin():
        await s.execute(
            text("UPDATE block_embeddings SET model_key = 'other-model@1' WHERE page_id = :p"),
            {"p": page},
        )
    assert block_uuid(page, "c1") not in ids(await run(kenv, as_user, c, query, mode="semantic"))


async def test_sets_hnsw_iterative_scan_for_the_transaction(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    async with as_user(c.a.owner.user_id) as session:
        await retrieve(
            session,
            user_id=c.a.owner.user_id,
            workspace_id=c.a.workspace_id,
            query="pasta",
            top_k=3,
            embedder=kenv.embedder,
            settings=kenv.settings,
        )
        scan = (await session.execute(text("SHOW hnsw.iterative_scan"))).scalar_one()
        ef = (await session.execute(text("SHOW hnsw.ef_search"))).scalar_one()
    assert scan == "relaxed_order"
    assert int(ef) >= 40
    async with as_user(c.a.owner.user_id) as session:  # SET LOCAL: gone with the transaction
        assert (await session.execute(text("SHOW hnsw.iterative_scan"))).scalar_one() == "off"


async def test_candidate_rows_are_fetched_in_one_query(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any, app_engine: AsyncEngine
) -> None:
    c = await seed_corpus(kenv, make_actor)
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        statements.append(statement)

    event.listen(app_engine.sync_engine, "before_cursor_execute", record)
    try:
        result = await run(kenv, as_user, c, "the budget tomato rank search", top_k=50)
    finally:
        event.remove(app_engine.sync_engine, "before_cursor_execute", record)
    assert len(result.results) >= 5
    block_reads = [s for s in statements if "FROM blocks b" in s and "b.id = ANY" in s]
    assert len(block_reads) == 1
    # membership + set_config(user) + lexical + set_config(hnsw) + semantic + candidates
    assert len(statements) <= 8


async def test_input_bounds(kenv: KnowledgeEnv, make_actor: Any, as_user: Any) -> None:
    c = await seed_corpus(kenv, make_actor)
    for query in ("", "   ", "x" * 501):
        with pytest.raises(InvalidQueryError):
            await run(kenv, as_user, c, query)
    for top_k in (0, 51):
        with pytest.raises(InvalidQueryError):
            await run(kenv, as_user, c, "budget", top_k=top_k)
    with pytest.raises(InvalidQueryError):
        await run(kenv, as_user, c, "budget", page_ids=[uuid4() for _ in range(51)])
    assert await run(kenv, as_user, c, "x" * 500, mode="lexical") is not None


async def test_timeout_is_enforced(kenv: KnowledgeEnv, make_actor: Any, as_user: Any) -> None:
    c = await seed_corpus(kenv, make_actor)

    class Slow(HashEmbedder):
        def embed_query(self, text: str) -> list[float]:
            import time

            time.sleep(0.5)
            return super().embed_query(text)

    slow = AsyncEmbedder(Slow(), EmbedderInfo("hash-test-double@v1", "h", "v1", 384))
    fast_settings = kenv.settings.model_copy(update={"retrieval_timeout_seconds": 0.05})
    async with as_user(c.a.owner.user_id) as session:
        with pytest.raises(RetrievalTimeoutError):
            await retrieve(
                session,
                user_id=c.a.owner.user_id,
                workspace_id=c.a.workspace_id,
                query="tomato",
                top_k=5,
                embedder=slow,
                settings=fast_settings,
            )
    await asyncio.sleep(0.6)  # let the worker thread finish before teardown


async def test_non_member_gets_not_found_before_any_query(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    with pytest.raises(NotFoundError):
        async with as_user(c.b.owner.user_id) as session:
            await retrieve(
                session,
                user_id=c.b.owner.user_id,
                workspace_id=c.a.workspace_id,
                query="tomato",
                top_k=5,
                embedder=kenv.embedder,
                settings=kenv.settings,
            )
