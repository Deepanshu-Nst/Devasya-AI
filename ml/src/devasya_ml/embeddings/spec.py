"""Pinned embedding model specifications."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EmbeddingModelSpec(BaseModel):
    """Everything that determines the vectors a model produces.

    ``model_key`` is stored with every vector. Vectors with different keys are never
    compared, so changing the model, revision or query instruction requires re-indexing.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    dimensions: int = Field(ge=1, le=4096)
    similarity: Literal["cosine"] = "cosine"
    normalize: bool = True
    # Prefix applied to queries only (asymmetric retrieval). Documents are not prefixed.
    query_instruction: str = ""
    max_seq_length: int = Field(default=512, ge=16, le=8192)

    @property
    def model_key(self) -> str:
        return f"{self.name}@{self.revision[:12]}"


# BAAI/bge-small-en-v1.5: 33M parameters, 384 dimensions, MIT licence, CPU friendly.
# Revision pinned to the Hugging Face commit used for every stored vector.
DEFAULT_EMBEDDING_MODEL = EmbeddingModelSpec(
    name="BAAI/bge-small-en-v1.5",
    revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    dimensions=384,
    query_instruction="Represent this sentence for searching relevant passages: ",
    max_seq_length=512,
)
