"""Embedder and reranker construction for evaluation (pinned revisions, no silent fallback)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from devasya_ml._device import DeviceChoice
from devasya_ml.embeddings import DEFAULT_EMBEDDING_MODEL, BiEncoder, EmbeddingModelSpec
from devasya_ml.evaluation.report import ModelRef
from devasya_ml.reranking.cross_encoder import (
    DEFAULT_RERANKER_MODEL,
    CrossEncoderReranker,
    RerankerModelSpec,
)

from devasya_api.knowledge.providers import AsyncEmbedder, AsyncReranker, EmbedderInfo

# Revisions are the local Hugging Face snapshots used for the published numbers.
MINILM_EMBEDDING = EmbeddingModelSpec(
    name="sentence-transformers/all-MiniLM-L6-v2",
    revision="1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    dimensions=384,
    query_instruction="",
    max_seq_length=256,
)
BGE_RERANKER_BASE = RerankerModelSpec(
    name="BAAI/bge-reranker-base",
    revision="2cfc18c9415c912f9d8155881c133215df768a70",
    max_length=512,
)
EMBEDDING_SPECS = {
    "bge-small": DEFAULT_EMBEDDING_MODEL,
    "all-minilm": MINILM_EMBEDDING,
}
RERANKER_SPECS = {
    "minilm-l6": DEFAULT_RERANKER_MODEL,
    "bge-reranker-base": BGE_RERANKER_BASE,
}


@dataclass
class Loaded:
    embedder: AsyncEmbedder
    spec: EmbeddingModelSpec
    encoder: BiEncoder


def make_embedder(
    spec: EmbeddingModelSpec, *, device: DeviceChoice, batch_size: int = 32
) -> Loaded:
    """Embedder with a one-entry query cache so repeated modes do not hide embed latency."""
    encoder = BiEncoder(spec, device=device, batch_size=batch_size, local_files_only=True)
    embedder = AsyncEmbedder(
        encoder,
        EmbedderInfo(spec.model_key, spec.name, spec.revision, spec.dimensions),
        cache_size=1,
        loader=encoder.load,
    )
    return Loaded(embedder, spec, encoder)


def make_reranker(
    spec: RerankerModelSpec, *, device: DeviceChoice, batch_size: int = 16
) -> tuple[AsyncReranker, CrossEncoderReranker]:
    inner = CrossEncoderReranker(spec, device=device, batch_size=batch_size, local_files_only=True)
    return AsyncReranker(inner, loader=inner.load), inner


def make_fine_tuned_reranker(
    path: Path, base: RerankerModelSpec, *, device: DeviceChoice
) -> tuple[AsyncReranker, CrossEncoderReranker]:
    """Reranker from a local artifact directory (see ``devasya_ml.training.reranker``)."""
    spec = RerankerModelSpec.model_construct(  # local path, no hub revision
        name=str(path), revision="0" * 40, max_length=base.max_length
    )
    return make_reranker(spec, device=device)


def embedding_ref(loaded: Loaded) -> ModelRef:
    return ModelRef(
        role="embedding",
        name=loaded.spec.name,
        revision=loaded.spec.revision,
        dimensions=loaded.spec.dimensions,
        device=loaded.encoder.device,
    )


def reranker_ref(
    spec: RerankerModelSpec, inner: CrossEncoderReranker, role: str = "reranker"
) -> ModelRef:
    return ModelRef(role=role, name=spec.name, revision=spec.revision, device=inner.device)
