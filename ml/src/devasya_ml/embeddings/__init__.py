"""Bi-Encoder embeddings: model specification and local sentence-transformers inference."""

from devasya_ml.embeddings.bi_encoder import BiEncoder, Embedder
from devasya_ml.embeddings.spec import DEFAULT_EMBEDDING_MODEL, EmbeddingModelSpec

__all__ = ["DEFAULT_EMBEDDING_MODEL", "BiEncoder", "Embedder", "EmbeddingModelSpec"]
