"""Async embedding and reranking providers.

The model wrappers in ``devasya_ml`` are synchronous and CPU bound. These classes run every
inference call in a worker thread (``asyncio.to_thread``) behind a semaphore, so the event
loop is never blocked and concurrent inference is bounded. Heavy libraries (torch) are
imported only when a model is first used (API) or at worker startup (``load``).

``EMBEDDING_PROVIDER=disabled`` / ``RERANKER_PROVIDER=disabled`` build no provider
(``None``): callers report the semantic or rerank stage as unavailable. Zero vectors are
never produced as a stand-in.

Fine-tuned artifacts (``EMBEDDING_ARTIFACT_DIR`` / ``RERANKER_ARTIFACT_DIR``, layout in
docs/architecture/model-registry.md) are verified through ``devasya_ml.registry`` (task,
version directory, weights sha256) before use. A missing or invalid artifact logs a warning
and the base model is used; ``model_key`` always names the active model (``<name>@<version>``
for an artifact, ``<hub name>@<revision[:12]>`` for the base model).
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from devasya_api.core.config import Settings
from devasya_api.db.models import EMBEDDING_DIMENSIONS
from devasya_api.knowledge.cache import QueryEmbeddingCache
from devasya_api.knowledge.errors import EmbeddingDimensionError, ProviderUnavailableError
from devasya_api.knowledge.hashing import (
    HASH_DIMENSIONS,
    HASH_MODEL_NAME,
    HASH_MODEL_REVISION,
    HashEmbedder,
)

if TYPE_CHECKING:  # pragma: no cover
    from devasya_ml.registry import ArtifactRecord

QUERY_CACHE_SIZE = 1024
_logger = logging.getLogger("devasya_api.knowledge.providers")


def verified_artifact(directory: Path | None, task: str) -> ArtifactRecord | None:
    """Registry record of a valid artifact, or ``None`` (unset, or rejected with a warning).

    Logs only the task, the directory name and the problem class (no paths or content).
    """
    if directory is None:
        return None
    from devasya_ml.registry import inspect_artifact

    record = inspect_artifact(directory, expected_task=task)
    if not record.valid:
        _logger.warning(
            "model artifact rejected; using the base model",
            extra={"task": task, "artifact": directory.name, "problem": record.problem},
        )
        return None
    _logger.info(
        "model artifact verified",
        extra={"task": task, "model_key": record.model_key},
    )
    return record


class SyncEmbedder(Protocol):
    @property
    def model_key(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class SyncReranker(Protocol):
    @property
    def model_key(self) -> str: ...

    def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


@dataclass(frozen=True, slots=True)
class EmbedderInfo:
    """Metadata stored with every vector."""

    model_key: str
    model_name: str
    model_revision: str
    dimensions: int


class AsyncEmbedder:
    """Thread-offloaded, concurrency-bounded embedder with a small query cache."""

    def __init__(
        self,
        inner: SyncEmbedder,
        info: EmbedderInfo,
        *,
        max_concurrency: int = 1,
        cache_size: int = QUERY_CACHE_SIZE,
        loader: Callable[[], None] | None = None,
    ) -> None:
        self._inner = inner
        self.info = info
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._cache = QueryEmbeddingCache(cache_size)
        self._loader = loader

    @property
    def model_key(self) -> str:
        return self.info.model_key

    @property
    def cache(self) -> QueryEmbeddingCache:
        return self._cache

    async def load(self) -> None:
        """Load model weights now (worker startup). A no-op for providers without weights."""
        if self._loader is not None:
            loader = self._loader
            async with self._semaphore:
                await asyncio.to_thread(loader)

    def _validate(self, vectors: list[list[float]], expected_count: int) -> list[list[float]]:
        if len(vectors) != expected_count:
            raise EmbeddingDimensionError("embedding count does not match input count")
        for vector in vectors:
            if len(vector) != self.info.dimensions or len(vector) != EMBEDDING_DIMENSIONS:
                raise EmbeddingDimensionError("embedding dimension mismatch")
            if not all(math.isfinite(x) for x in vector):
                raise EmbeddingDimensionError("embedding contains non-finite values")
            if not any(vector):
                raise EmbeddingDimensionError("embedding is a zero vector")
        return vectors

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        batch = list(texts)
        async with self._semaphore:
            vectors = await asyncio.to_thread(self._inner.embed_documents, batch)
        return self._validate(vectors, len(batch))

    async def embed_query(self, query: str) -> list[float]:
        cached = self._cache.get(self.info.model_key, query)
        if cached is not None:
            return cached
        async with self._semaphore:
            vector = await asyncio.to_thread(self._inner.embed_query, query)
        self._validate([vector], 1)
        self._cache.put(self.info.model_key, query, vector)
        return vector


class AsyncReranker:
    """Thread-offloaded, concurrency-bounded Cross-Encoder scorer."""

    def __init__(
        self,
        inner: SyncReranker,
        *,
        max_concurrency: int = 1,
        loader: Callable[[], None] | None = None,
    ) -> None:
        self._inner = inner
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._loader = loader

    @property
    def model_key(self) -> str:
        return self._inner.model_key

    async def load(self) -> None:
        if self._loader is not None:
            loader = self._loader
            async with self._semaphore:
                await asyncio.to_thread(loader)

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        batch = list(passages)
        async with self._semaphore:
            scores = await asyncio.to_thread(self._inner.score, query, batch)
        if len(scores) != len(batch) or not all(math.isfinite(s) for s in scores):
            raise ProviderUnavailableError("reranker returned invalid scores")
        return scores


def build_embedder(settings: Settings) -> AsyncEmbedder | None:
    """Embedder for ``settings.embedding_provider`` (``None`` when disabled)."""
    provider = settings.embedding_provider
    if provider == "disabled":
        return None
    if provider == "hash":
        hash_inner = HashEmbedder(HASH_DIMENSIONS)
        info = EmbedderInfo(
            model_key=hash_inner.model_key,
            model_name=HASH_MODEL_NAME,
            model_revision=HASH_MODEL_REVISION,
            dimensions=HASH_DIMENSIONS,
        )
        return AsyncEmbedder(hash_inner, info, max_concurrency=settings.embedding_max_concurrency)
    # "local": importing devasya_ml.embeddings is cheap; torch loads on first inference.
    from devasya_ml.embeddings import DEFAULT_EMBEDDING_MODEL, BiEncoder

    spec = DEFAULT_EMBEDDING_MODEL.model_copy(
        update={
            "name": settings.embedding_model,
            "revision": settings.embedding_model_revision,
        }
    )
    if spec.model_key != settings.embedding_model_key:  # pragma: no cover - defensive
        raise ProviderUnavailableError("embedding model key mismatch")
    record = verified_artifact(settings.embedding_artifact_dir, "embeddings")
    if record is not None and settings.embedding_artifact_dir is not None:
        # Same query instruction and normalisation as the base model it was tuned from;
        # BiEncoder.load() enforces the 384 dimensions of the pgvector column.
        key = str(record.model_key)
        encoder = BiEncoder(
            spec,
            device=settings.embedding_device,
            batch_size=settings.embedding_batch_size,
            local_dir=settings.embedding_artifact_dir,
            model_key=key,
        )
        info = EmbedderInfo(key, str(record.name), str(record.version), spec.dimensions)
    else:
        encoder = BiEncoder(
            spec,
            device=settings.embedding_device,
            batch_size=settings.embedding_batch_size,
            local_files_only=hub_local_files_only(settings, spec.name, spec.revision),
        )
        info = EmbedderInfo(spec.model_key, spec.name, spec.revision, spec.dimensions)
    if info.dimensions != EMBEDDING_DIMENSIONS:  # pragma: no cover - defensive
        raise EmbeddingDimensionError("embedding model dimension does not match the index")
    return AsyncEmbedder(
        encoder,
        info,
        max_concurrency=settings.embedding_max_concurrency,
        loader=encoder.load,
    )


def hub_local_files_only(settings: Settings, name: str, revision: str | None) -> bool:
    """Whether to load ``name@revision`` from the local Hugging Face cache only (M9).

    ``auto`` avoids the Hub's per-file HEAD requests at every start once the pinned revision
    is cached, and still downloads it the first time. Never raises.
    """
    if settings.model_hub_access == "offline":
        return True
    if settings.model_hub_access == "online":
        return False
    try:
        from huggingface_hub import try_to_load_from_cache

        def cached(filename: str) -> bool:
            path = try_to_load_from_cache(repo_id=name, filename=filename, revision=revision)
            return isinstance(path, str)

        # sentence-transformers needs the config and one weights file; a partial snapshot
        # (only the files it downloaded) is enough, a full repo snapshot is not required.
        return cached("config.json") and (
            cached("model.safetensors") or cached("pytorch_model.bin")
        )
    except Exception:  # noqa: BLE001 - hub client unavailable: let it go online
        return False


def build_reranker(settings: Settings) -> AsyncReranker | None:
    """Reranker for ``settings.reranker_provider`` (``None`` when disabled)."""
    if settings.reranker_provider == "disabled":
        return None
    from devasya_ml.reranking import DEFAULT_RERANKER_MODEL, CrossEncoderReranker

    spec = DEFAULT_RERANKER_MODEL.model_copy(
        update={"name": settings.reranker_model, "revision": settings.reranker_model_revision}
    )
    record = verified_artifact(settings.reranker_artifact_dir, "reranking")
    if record is not None and settings.reranker_artifact_dir is not None:
        reranker = CrossEncoderReranker(
            spec,
            device=settings.reranker_device,
            batch_size=settings.reranker_batch_size,
            local_dir=settings.reranker_artifact_dir,
            model_key=str(record.model_key),
        )
    else:
        reranker = CrossEncoderReranker(
            spec,
            device=settings.reranker_device,
            batch_size=settings.reranker_batch_size,
            local_files_only=hub_local_files_only(settings, spec.name, spec.revision),
        )
    return AsyncReranker(
        reranker, max_concurrency=settings.embedding_max_concurrency, loader=reranker.load
    )
