"""Hash test double, provider wrapper (threading, dimension checks) and query cache."""

from __future__ import annotations

import asyncio
import math
import threading
from collections.abc import Sequence

import pytest

from devasya_api.core.config import Settings
from devasya_api.knowledge.cache import QueryEmbeddingCache
from devasya_api.knowledge.errors import EmbeddingDimensionError
from devasya_api.knowledge.hashing import HASH_MODEL_KEY, HashEmbedder
from devasya_api.knowledge.providers import (
    AsyncEmbedder,
    EmbedderInfo,
    build_embedder,
    build_reranker,
)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_hash_embedder_is_deterministic_and_normalised() -> None:
    embedder = HashEmbedder()
    first = embedder.embed_documents(["Vector databases index embeddings", "second text"])
    again = embedder.embed_documents(["Vector databases index embeddings", "second text"])
    assert first == again
    assert embedder.model_key == HASH_MODEL_KEY == "hash-test-double@v1"
    for vector in first:
        assert len(vector) == 384
        assert math.isclose(math.sqrt(sum(x * x for x in vector)), 1.0, rel_tol=1e-9)


def test_hash_embedder_similarity_follows_shared_words() -> None:
    e = HashEmbedder()
    a, b, c = e.embed_documents(
        ["postgres vector index", "postgres vector search", "gardening tomatoes soil"]
    )
    assert _cosine(a, b) > _cosine(a, c)


def test_hash_embedder_never_returns_a_zero_vector() -> None:
    vector = HashEmbedder().embed_query("")
    assert any(vector)
    assert math.isclose(sum(x * x for x in vector), 1.0)


def test_query_cache_is_bounded_lru_keyed_by_model_and_query() -> None:
    cache = QueryEmbeddingCache(2)
    cache.put("m", "a", [1.0])
    cache.put("m", "b", [2.0])
    assert cache.get("m", "a") == [1.0]  # refreshes "a"
    cache.put("m", "c", [3.0])  # evicts "b"
    assert cache.get("m", "b") is None
    assert cache.get("m", "a") == [1.0]
    assert cache.get("other-model", "a") is None
    assert len(cache) == 2
    with pytest.raises(ValueError, match="positive"):
        QueryEmbeddingCache(0)


def test_query_cache_returns_copies() -> None:
    cache = QueryEmbeddingCache(2)
    cache.put("m", "a", [1.0, 2.0])
    got = cache.get("m", "a")
    assert got is not None
    got.append(9.0)
    assert cache.get("m", "a") == [1.0, 2.0]


class _Recording:
    """Inner embedder that records the thread it ran on."""

    model_key = "rec@1"
    dimensions = 384

    def __init__(self, dims: int = 384, *, zero: bool = False) -> None:
        self.dims = dims
        self.zero = zero
        self.threads: set[int] = set()
        self.calls = 0

    def _vec(self) -> list[float]:
        self.threads.add(threading.get_ident())
        self.calls += 1
        return [0.0 if self.zero else 1.0 / math.sqrt(self.dims)] * self.dims

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec() for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec()


def _wrap(inner: _Recording, max_concurrency: int = 1) -> AsyncEmbedder:
    info = EmbedderInfo("rec@1", "rec", "1", 384)
    return AsyncEmbedder(inner, info, max_concurrency=max_concurrency)


async def test_inference_runs_off_the_event_loop_thread() -> None:
    inner = _Recording()
    embedder = _wrap(inner)
    await embedder.embed_documents(["a", "b"])
    await embedder.embed_query("q")
    assert inner.threads
    assert threading.get_ident() not in inner.threads


async def test_query_embeddings_are_cached() -> None:
    inner = _Recording()
    embedder = _wrap(inner)
    await embedder.embed_query("same")
    await embedder.embed_query("same")
    assert inner.calls == 1
    await embedder.embed_query("other")
    assert inner.calls == 2


async def test_concurrency_is_bounded_by_the_semaphore() -> None:
    active = 0
    peak = 0
    lock = threading.Lock()

    class Slow(_Recording):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            threading.Event().wait(0.05)
            with lock:
                active -= 1
            return super().embed_documents(texts)

    embedder = _wrap(Slow(), max_concurrency=2)
    await asyncio.gather(*(embedder.embed_documents(["x"]) for _ in range(6)))
    assert peak == 2


async def test_dimension_mismatch_is_a_safe_error() -> None:
    embedder = _wrap(_Recording(dims=3))
    with pytest.raises(EmbeddingDimensionError, match="dimension mismatch") as info:
        await embedder.embed_documents(["secret document text"])
    assert "secret" not in str(info.value)
    with pytest.raises(EmbeddingDimensionError):
        await embedder.embed_query("q")


async def test_zero_vectors_are_rejected() -> None:
    with pytest.raises(EmbeddingDimensionError, match="zero vector"):
        await _wrap(_Recording(zero=True)).embed_documents(["x"])


async def test_empty_input_does_no_inference() -> None:
    inner = _Recording()
    assert await _wrap(inner).embed_documents([]) == []
    assert inner.calls == 0


def test_disabled_providers_build_nothing_and_hash_builds_double() -> None:
    disabled = Settings(app_env="test", embedding_provider="disabled", reranker_provider="disabled")
    assert build_embedder(disabled) is None
    assert build_reranker(disabled) is None
    hashed = build_embedder(Settings(app_env="test", embedding_provider="hash"))
    assert hashed is not None
    assert hashed.model_key == "hash-test-double@v1"


def test_hash_provider_refused_outside_development_and_test() -> None:
    with pytest.raises(ValueError, match="test double"):
        Settings(app_env="staging", embedding_provider="hash")


def test_local_provider_builds_without_importing_torch() -> None:
    import sys

    sys.modules.pop("torch", None)
    local = build_embedder(Settings(app_env="test", embedding_provider="local"))
    assert local is not None
    assert local.model_key == Settings(_env_file=None).embedding_model_key
    assert local.info.dimensions == 384
    assert "torch" not in sys.modules
