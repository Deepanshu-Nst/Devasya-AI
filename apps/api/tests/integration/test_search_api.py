# ruff: noqa: F811  (fixtures imported from the shared harness are redefined as arguments)
"""POST /workspaces/{id}/search over HTTP (real Postgres, signed JWTs, restricted roles)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI

from tests.integration.conftest import Api
from tests.integration.knowledge_support import (
    BlockSpec,
    KnowledgeEnv,
    block_uuid,
    fake_reranker,
    kenv,  # noqa: F401
    seed_corpus,
)

pytestmark = pytest.mark.integration


async def test_search_response_shape_and_citation_route(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    page = c.a.pages["Search architecture"]
    r = await kenv.search(c.a.owner, c.a.workspace_id, "reciprocal rank fusion", top_k=3)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"results", "diagnostics"}
    assert set(body["diagnostics"]) == {
        "lexical_candidates",
        "semantic_candidates",
        "fused_candidates",
        "reranked",
        "semantic_available",
        "timings_ms",
    }
    assert body["diagnostics"]["semantic_available"] is True
    assert len(body["results"]) == 3
    top = body["results"][0]
    assert set(top) == {
        "rank",
        "block_id",
        "source_block_id",
        "page_id",
        "page_title",
        "heading_path",
        "block_type",
        "excerpt",
        "source_revision",
        "scores",
        "citation",
    }
    assert top["rank"] == 1
    assert top["block_id"] == str(block_uuid(page, "s1"))
    assert top["source_block_id"] == "s1"
    assert top["page_title"] == "Search architecture"
    assert top["heading_path"] == ["Hybrid retrieval"]
    assert top["block_type"] == "paragraph"
    assert set(top["scores"]) == {"lexical_rank", "semantic_rank", "rrf", "rerank"}
    assert top["scores"]["rerank"] is None
    assert top["citation"] == {
        "page_id": str(page),
        "block_id": str(block_uuid(page, "s1")),
        "source_block_id": "s1",
        "route": f"/pages/{page}?workspace={c.a.workspace_id}&block=s1",
    }


async def test_excerpt_is_capped_at_300_characters(kenv: KnowledgeEnv, make_actor: Any) -> None:
    long_text = "wombat " * 100
    t = await kenv.tenant(make_actor("Wendy"), {"Long": [BlockSpec("l1", long_text.strip())]})
    await kenv.index_all(t)
    r = await kenv.search(t.owner, t.workspace_id, "wombat", mode="lexical")
    excerpt = r.json()["results"][0]["excerpt"]
    assert len(excerpt) <= 300
    assert excerpt.endswith("…")
    short = await kenv.tenant(make_actor("Sam"), {"Short": [BlockSpec("s", "tiny koala note")]})
    await kenv.index_all(short)
    got = await kenv.search(short.owner, short.workspace_id, "koala", mode="lexical")
    assert got.json()["results"][0]["excerpt"] == "tiny koala note"


async def test_rerank_stage_is_reported(kenv: KnowledgeEnv, make_actor: Any, app: FastAPI) -> None:
    c = await seed_corpus(kenv, make_actor)
    app.state.reranker = fake_reranker(["cross encoder"])
    r = await kenv.search(c.a.owner, c.a.workspace_id, "rank fusion lexical vector ranking")
    body = r.json()
    assert body["diagnostics"]["reranked"] is True
    assert body["results"][0]["source_block_id"] == "s2"
    assert body["results"][0]["scores"]["rerank"] == 1.0
    off = await kenv.search(
        c.a.owner, c.a.workspace_id, "rank fusion lexical vector ranking", rerank=False
    )
    assert off.json()["diagnostics"]["reranked"] is False
    assert off.json()["results"][0]["source_block_id"] == "s1"


async def test_validation_errors_are_422(kenv: KnowledgeEnv, make_actor: Any) -> None:
    c = await seed_corpus(kenv, make_actor)
    ws = c.a.workspace_id
    bad_bodies: list[dict[str, Any]] = [
        {},
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 501},
        {"query": "ok", "top_k": 0},
        {"query": "ok", "top_k": 51},
        {"query": "ok", "page_ids": [str(uuid4()) for _ in range(51)]},
        {"query": "ok", "page_ids": ["not-a-uuid"]},
        {"query": "ok", "mode": "fuzzy"},
        {"query": "ok", "workspace_id": str(uuid4())},  # workspace comes from the path only
    ]
    for body in bad_bodies:
        r = await kenv.api.post(c.a.owner, f"/workspaces/{ws}/search", body)
        assert r.status_code == 422, (body, r.text)
        assert r.json()["error"]["code"] == "validation_error"
    ok = await kenv.search(c.a.owner, ws, "x" * 500)
    assert ok.status_code == 200


async def test_requires_authentication(kenv: KnowledgeEnv, make_actor: Any) -> None:
    c = await seed_corpus(kenv, make_actor)
    r = await kenv.api.client.post(
        f"/api/v1/workspaces/{c.a.workspace_id}/search", json={"query": "pasta"}
    )
    assert r.status_code == 401


async def test_non_member_gets_404_and_other_workspace_data_is_unreachable(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    probe = await kenv.search(c.b.owner, c.a.workspace_id, "pasta")
    assert probe.status_code == 404
    assert probe.json()["error"]["code"] == "not_found"
    unknown = await kenv.search(c.b.owner, uuid4(), "pasta")
    assert unknown.status_code == 404
    assert probe.json()["error"]["message"] == unknown.json()["error"]["message"]

    # A's member searching A never sees B's text, whatever the mode.
    for mode in ("hybrid", "lexical", "semantic"):
        r = await kenv.search(c.a.owner, c.a.workspace_id, "zebra migration secret plan", mode=mode)
        assert r.status_code == 200
        assert "zebra" not in r.text.lower().replace("zebra plans", ""), mode
        assert all(h["page_id"] in set(map(str, c.a.pages.values())) for h in r.json()["results"])
    # ...and B finds its own.
    mine = await kenv.search(c.b.owner, c.b.workspace_id, "zebra migration", mode="lexical")
    assert mine.json()["results"][0]["source_block_id"] == "z1"


async def test_foreign_and_unknown_page_ids_are_rejected_identically(
    kenv: KnowledgeEnv, make_actor: Any
) -> None:
    c = await seed_corpus(kenv, make_actor)
    foreign = await kenv.search(
        c.a.owner, c.a.workspace_id, "zebra", page_ids=[str(c.b.pages["Zebra plans"])]
    )
    unknown = await kenv.search(c.a.owner, c.a.workspace_id, "zebra", page_ids=[str(uuid4())])
    assert foreign.status_code == unknown.status_code == 422
    assert foreign.json()["error"]["code"] == unknown.json()["error"]["code"] == "invalid_page_ids"
    assert foreign.json()["error"]["message"] == unknown.json()["error"]["message"]
    # B's block ids are not page ids either.
    block = block_uuid(c.b.pages["Zebra plans"], "z1")
    assert (
        await kenv.search(c.a.owner, c.a.workspace_id, "zebra", page_ids=[str(block)])
    ).status_code == 422


async def test_page_ids_filter_limits_results(kenv: KnowledgeEnv, make_actor: Any) -> None:
    c = await seed_corpus(kenv, make_actor)
    cooking = c.a.pages["Cooking notes"]
    r = await kenv.search(
        c.a.owner, c.a.workspace_id, "tomato sauce pasta", page_ids=[str(cooking)]
    )
    pages = {h["page_id"] for h in r.json()["results"]}
    assert pages == {str(cooking)}


async def test_archived_pages_do_not_appear(kenv: KnowledgeEnv, make_actor: Any) -> None:
    c = await seed_corpus(kenv, make_actor)
    before = await kenv.search(c.a.owner, c.a.workspace_id, "quarterly budget review march")
    assert str(c.a.pages["Budget"]) in {h["page_id"] for h in before.json()["results"]}
    await kenv.archive_page(c.a, "Budget")
    after = await kenv.search(c.a.owner, c.a.workspace_id, "quarterly budget review march")
    assert str(c.a.pages["Budget"]) not in {h["page_id"] for h in after.json()["results"]}


async def test_revoked_membership_loses_search_immediately(
    kenv: KnowledgeEnv, make_actor: Any, as_user: Any
) -> None:
    from sqlalchemy import text

    c = await seed_corpus(kenv, make_actor)
    member = make_actor("Mia")
    await kenv.api.bootstrap(member)
    async with as_user(c.a.owner.user_id) as s:
        await s.execute(
            text("INSERT INTO memberships (workspace_id, user_id, role) VALUES (:w, :u, 'viewer')"),
            {"w": c.a.workspace_id, "u": member.user_id},
        )
    ok = await kenv.search(member, c.a.workspace_id, "tomato sauce")
    assert ok.status_code == 200
    assert ok.json()["results"]

    removed = await kenv.api.delete(
        c.a.owner, f"/workspaces/{c.a.workspace_id}/members/{member.user_id}"
    )
    assert removed.status_code == 204, removed.text
    gone = await kenv.search(member, c.a.workspace_id, "tomato sauce")
    assert gone.status_code == 404
    assert "results" not in gone.json()


async def test_semantic_mode_without_embedder_is_503_and_hybrid_degrades(
    kenv: KnowledgeEnv, make_actor: Any, app: FastAPI
) -> None:
    c = await seed_corpus(kenv, make_actor)
    app.state.embedder = None
    sem = await kenv.search(c.a.owner, c.a.workspace_id, "tomato", mode="semantic")
    assert sem.status_code == 503
    assert sem.json()["error"]["code"] == "semantic_search_unavailable"
    hybrid = await kenv.search(c.a.owner, c.a.workspace_id, "tomato sauce")
    assert hybrid.status_code == 200
    assert hybrid.json()["diagnostics"]["semantic_available"] is False
    assert hybrid.json()["results"]


async def test_api_uses_the_indexing_pipeline_end_to_end(
    kenv: KnowledgeEnv, make_actor: Any, api: Api
) -> None:
    # A page edited after indexing is findable semantically only after the event is handled.
    t = await kenv.tenant(make_actor("Eve"), {"Notes": [BlockSpec("n1", "ocelot habitat notes")]})
    r = await kenv.search(t.owner, t.workspace_id, "ocelot habitat", mode="semantic")
    assert r.status_code == 200
    assert r.json()["results"] == []  # not indexed yet; lexical would already find it
    lex = await kenv.search(t.owner, t.workspace_id, "ocelot habitat", mode="lexical")
    assert len(lex.json()["results"]) == 1
    await kenv.index_all(t)
    after = await kenv.search(t.owner, t.workspace_id, "ocelot habitat", mode="semantic")
    assert after.json()["results"][0]["source_block_id"] == "n1"
