"""Fine-tuning configurations (JSON files under ml/training/, validated)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from devasya_ml.common.artifacts import SemVer, Slug


class RerankerTrainConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: SemVer
    name: Slug
    base_model: str
    base_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    seed: int
    epochs: int = Field(ge=1, le=10)
    batch_size: int = Field(ge=1, le=128)
    learning_rate: float = Field(gt=0, le=1e-3)
    warmup_ratio: float = Field(ge=0, le=0.5)
    weight_decay: float = Field(ge=0, le=1)
    max_length: int = Field(ge=32, le=512)
    hard_negatives_per_positive: int = Field(ge=1, le=10)
    random_negatives_per_positive: int = Field(ge=0, le=5)
    validation_every_nth_query: int = Field(ge=2, le=20)
    device: Literal["cpu", "mps", "cuda"] = "cpu"


def load_config(path: Path) -> RerankerTrainConfig:
    return RerankerTrainConfig.model_validate_json(path.read_text())


class EmbeddingTrainConfig(BaseModel):
    """Bi-Encoder contrastive fine-tuning (``training/embeddings.config.json``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: SemVer
    name: Slug
    base_model: str
    base_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    dimensions: Literal[384] = 384
    query_instruction: str
    seed: int
    epochs: int = Field(ge=1, le=10)
    batch_size: int = Field(ge=2, le=64)
    learning_rate: float = Field(gt=0, le=1e-3)
    warmup_ratio: float = Field(ge=0, le=0.5)
    weight_decay: float = Field(ge=0, le=1)
    max_seq_length: int = Field(ge=32, le=512)
    # MultipleNegativesRankingLoss scale (1 / temperature) on cosine similarities.
    scale: float = Field(gt=0, le=100)
    hard_negatives_per_pair: int = Field(ge=0, le=3)
    synthetic_heading_queries: bool = True
    synthetic_keyword_queries: bool = True
    keyword_query_terms: int = Field(default=4, ge=2, le=8)
    validation_every_nth_query: int = Field(ge=2, le=20)
    device: Literal["cpu", "mps", "cuda"] = "cpu"


def load_embedding_config(path: Path) -> EmbeddingTrainConfig:
    return EmbeddingTrainConfig.model_validate_json(path.read_text())


class ClassifierTrainConfig(BaseModel):
    """Content-type classifier fine-tuning (``training/classifier.config.json``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: SemVer
    name: Slug
    base_model: str
    base_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    dataset_version: SemVer
    seed: int
    max_epochs: int = Field(ge=1, le=20)
    patience: int = Field(ge=1, le=10, description="epochs without val macro-F1 gain")
    batch_size: int = Field(ge=2, le=64)
    learning_rate: float = Field(gt=0, le=1e-3, description="encoder learning rate")
    head_learning_rate: float = Field(gt=0, le=1e-1)
    warmup_ratio: float = Field(ge=0, le=0.5)
    weight_decay: float = Field(ge=0, le=1)
    max_length: int = Field(ge=32, le=512)
    dropout: float = Field(ge=0, le=0.5)
    pooling: Literal["mean"] = "mean"
    device: Literal["cpu", "mps", "cuda"] = "cpu"


def load_classifier_config(path: Path) -> ClassifierTrainConfig:
    return ClassifierTrainConfig.model_validate_json(path.read_text())


class LinkPredictionConfig(BaseModel):
    """Graph ML link prediction (``training/graph_ml.config.json``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: SemVer
    name: Slug
    seed: int
    val_fraction: float = Field(gt=0, lt=0.5)
    test_fraction: float = Field(gt=0, lt=0.5)
    ranking_negatives: int = Field(ge=10, le=1000)
    hidden: int = Field(ge=4, le=512)
    dropout: float = Field(ge=0, le=0.8)
    learning_rate: float = Field(gt=0, le=0.1)
    weight_decay: float = Field(ge=0, le=0.1)
    max_epochs: int = Field(ge=1, le=2000)
    patience: int = Field(ge=1, le=500)
    min_epochs: int = Field(default=50, ge=1, le=2000)
    embedding_dim: int = Field(default=32, ge=0, le=256)
    supervision_ratio: float = Field(gt=0, lt=1)
    extra_seeds: tuple[int, ...] = Field(default=(), max_length=10)
    min_edges: int = Field(default=30, ge=5)


def load_link_prediction_config(path: Path) -> LinkPredictionConfig:
    return LinkPredictionConfig.model_validate_json(path.read_text())
