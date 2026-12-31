"""Report artifacts: ``ml/evaluation/reports/<run_id>/report.json`` and ``report.md``.

Reports hold configuration, aggregate metrics and per-query metrics keyed by synthetic query
id. They never contain document or query text.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from devasya_ml.evaluation.latency import LatencySummary

SCHEMA_VERSION = 1
RUN_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$"
_RUN_ID = re.compile(RUN_ID_PATTERN)

ReportKind = Literal[
    "retrieval",
    "embedding",
    "reranker",
    "benchmark",
    "reranker_training",
    "answers",
    # M6-M8 (docs/architecture/m6-m8-integration-contract.md section 4)
    "embedding_training",
    "classifier_training",
    "classifier",
    "link_prediction",
    "fairness",
    "graph_extraction",
    "graphrag",
    "agent_workflows",
    "security",
    "grounding",
]


def is_valid_run_id(value: str) -> bool:
    return _RUN_ID.fullmatch(value) is not None


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ModelRef(_Model):
    role: str
    name: str
    revision: str
    dimensions: int | None = None
    device: str | None = None


class Environment(_Model):
    hardware: str
    os: str
    python: str
    torch: str | None = None
    git_sha: str
    git_dirty: bool


class RunConfig(_Model):
    seed: int
    top_k: int
    k_values: tuple[int, ...] = (5, 10)
    lexical_candidates: int
    semantic_candidates: int
    rrf_k: int
    rerank_candidates: int
    models: tuple[ModelRef, ...] = ()
    notes: dict[str, str] = Field(default_factory=dict)


class DatasetRef(_Model):
    name: str
    version: str
    split: str
    content_sha256: str
    num_queries: int
    num_pages: int
    num_blocks: int
    synthetic: bool = True


class QueryScore(_Model):
    query_id: str
    type: str
    metrics: dict[str, float]
    first_relevant_rank: int | None = None


class AbstentionProbe(_Model):
    """How well the top retrieval score separates answerable from unanswerable queries."""

    score_name: str
    threshold: float
    accuracy: float
    false_abstention_rate: float
    false_answer_rate: float
    mean_top_score_answerable: float
    mean_top_score_unanswerable: float


class ModeReport(_Model):
    name: str
    description: str
    scored_queries: int
    overall: dict[str, float]
    by_type: dict[str, dict[str, float]]
    page_recall: dict[str, float] = Field(default_factory=dict)
    latency: LatencySummary
    candidates: dict[str, float] = Field(default_factory=dict)
    per_query: tuple[QueryScore, ...] = ()
    abstention: AbstentionProbe | None = None
    sanity: dict[str, float] = Field(default_factory=dict)


class Comparison(_Model):
    baseline: str
    candidate: str
    metric: str
    baseline_value: float
    candidate_value: float
    delta: float
    ci_low: float
    ci_high: float
    significant: bool


class RerankEffect(_Model):
    """Aggregated displacement of relevant blocks caused by the reranker (top-k)."""

    baseline: str
    candidate: str
    k: int
    queries: int
    moved_up: int
    moved_down: int
    dropped_out: int
    entered: int
    improved_queries: int
    worsened_queries: int
    unchanged_queries: int


class BenchmarkSize(_Model):
    blocks: int
    pages: int
    seed_seconds: float
    index_seconds: float
    embed_seconds: float
    embedding_blocks_per_second: float
    model_load_seconds: dict[str, float]
    latency: dict[str, LatencySummary]
    candidates: dict[str, float]
    blocks_table_bytes: int
    block_embeddings_table_bytes: int
    block_embeddings_index_bytes: int
    blocks_index_bytes: int
    rss_mb_after_index: float
    rss_mb_peak: float


class TrainingSummary(_Model):
    ran: bool
    status: str
    base_model: str
    base_revision: str
    artifact_version: str | None = None
    train_examples: int = 0
    epochs: int = 0
    seconds: float = 0.0
    final_loss: float | None = None
    config: dict[str, str] = Field(default_factory=dict)


class EvaluationReport(_Model):
    schema_version: int = SCHEMA_VERSION
    run_id: str = Field(pattern=RUN_ID_PATTERN)
    kind: ReportKind
    created_at: datetime
    title: str
    dataset: DatasetRef | None = None
    config: RunConfig
    environment: Environment
    modes: tuple[ModeReport, ...] = ()
    comparisons: tuple[Comparison, ...] = ()
    rerank_effects: tuple[RerankEffect, ...] = ()
    benchmarks: tuple[BenchmarkSize, ...] = ()
    training: TrainingSummary | None = None
    summary: dict[str, float | str] = Field(default_factory=dict)
    conclusions: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    # Kind-specific structured results (confusion matrices, per-group metrics, per-case
    # outcomes). JSON-compatible values only; never workspace content.
    details: dict[str, Any] = Field(default_factory=dict)


class ReportHeader(BaseModel):
    """What the dashboard lists for every report kind (retrieval, benchmark, answers, ...).

    Other fields are ignored here; the full document is served as stored.
    """

    model_config = ConfigDict(extra="ignore")

    run_id: str = Field(pattern=RUN_ID_PATTERN)
    kind: str
    created_at: datetime
    title: str
    dataset: DatasetRef | str | None = None
    dataset_version: str | None = None
    summary: dict[str, float | str] = Field(default_factory=dict)

    @property
    def dataset_name(self) -> str | None:
        return self.dataset.name if isinstance(self.dataset, DatasetRef) else self.dataset

    @property
    def dataset_version_label(self) -> str | None:
        if isinstance(self.dataset, DatasetRef):
            return self.dataset.version
        return self.dataset_version
