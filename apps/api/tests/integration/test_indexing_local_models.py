# ruff: noqa: F811  (fixtures imported from the shared harness are redefined as arguments)
"""End to end with the real local models (bge-small bi-encoder, MiniLM cross-encoder).

Skipped only when the pinned models are not in the local Hugging Face cache.
"""

from __future__ import annotations

import os
from typing import Any

import pytest
from fastapi import FastAPI

from devasya_api.knowledge.providers import build_embedder, build_reranker
from tests.integration.knowledge_support import (
    KnowledgeEnv,
    block_uuid,
    kenv,  # noqa: F401
    seed_corpus,
)

pytestmark = pytest.mark.integration


def _models_cached() -> bool:
    try:
        from devasya_ml.embeddings import DEFAULT_EMBEDDING_MODEL
        from devasya_ml.reranking import DEFAULT_RERANKER_MODEL
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return False
    for spec in (DEFAULT_EMBEDDING_MODEL, DEFAULT_RERANKER_MODEL):
        path = try_to_load_from_cache(spec.name, "config.json", revision=spec.revision)
        if not isinstance(path, str):
            return False
    return True


requires_models = pytest.mark.skipif(
    not _models_cached(), reason="pinned embedding/reranker models are not cached locally"
)


@pytest.fixture
async def local_env(kenv: KnowledgeEnv, app: FastAPI) -> KnowledgeEnv:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # cached models only; no network lookups
    settings = kenv.settings.model_copy(
        update={
            "embedding_provider": "local",
            "reranker_provider": "local",
            "embedding_device": "cpu",
            "reranker_device": "cpu",
        }
    )
    kenv.settings = settings
    kenv.embedder = build_embedder(settings)
    assert kenv.embedder is not None
    app.state.settings = settings
    app.state.embedder = kenv.embedder
    app.state.reranker = build_reranker(settings)
    return kenv


@requires_models
async def test_real_models_index_and_search_end_to_end(
    local_env: KnowledgeEnv, make_actor: Any
) -> None:
    env = local_env
    c = await seed_corpus(env, make_actor)
    rows = await env.embeddings(c.a.pages["Cooking notes"])
    assert len(rows) == 2
    assert rows[0]["model_key"] == "BAAI/bge-small-en-v1.5@5c38ec7c405e"
    assert rows[0]["model_name"] == "BAAI/bge-small-en-v1.5"
    assert rows[0]["model_revision"] == "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    assert rows[0]["dimensions"] == 384
    assert (await env.status(c.a.pages["Cooking notes"]))["embedding_model"] == rows[0]["model_key"]

    # Semantic: no shared words with the target block, so only meaning can find it.
    sem = await env.search(
        c.a.owner, c.a.workspace_id, "how long should noodles simmer", mode="semantic", rerank=False
    )
    assert sem.status_code == 200
    assert sem.json()["results"][0]["source_block_id"] == "c1"

    # Hybrid + real cross-encoder.
    hybrid = await env.search(
        c.a.owner, c.a.workspace_id, "which technique merges lexical and vector rankings"
    )
    body = hybrid.json()
    assert body["diagnostics"]["reranked"] is True
    assert body["diagnostics"]["semantic_available"] is True
    top = body["results"][0]
    assert top["page_id"] == str(c.a.pages["Search architecture"])
    assert top["block_id"] == str(block_uuid(c.a.pages["Search architecture"], "s1"))
    assert isinstance(top["scores"]["rerank"], float)
    scores = [h["scores"]["rerank"] for h in body["results"] if h["scores"]["rerank"] is not None]
    assert scores == sorted(scores, reverse=True)
