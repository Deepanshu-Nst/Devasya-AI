"""Offline evaluation: dataset, metrics, report artifacts (pure Python, no model imports)."""

from devasya_ml.evaluation.answer import (
    abstention_correct,
    abstention_stats,
    citation_scores,
    evidence_coverage,
    parse_cited_sentences,
    unsupported_claim_rate,
)
from devasya_ml.evaluation.dataset import (
    DATASET_NAME,
    DATASET_VERSION,
    EvalDataset,
    EvalQuery,
    load_split,
)
from devasya_ml.evaluation.latency import percentile, summarize_latency, throughput
from devasya_ml.evaluation.metrics import (
    displacement,
    ndcg_at_k,
    precision_at_k,
    query_metrics,
    recall_at_k,
    reciprocal_rank_at_k,
)
from devasya_ml.evaluation.report import EvaluationReport
from devasya_ml.evaluation.validate import validate_dataset

__all__ = [
    "DATASET_NAME",
    "DATASET_VERSION",
    "EvalDataset",
    "EvalQuery",
    "EvaluationReport",
    "abstention_correct",
    "abstention_stats",
    "citation_scores",
    "displacement",
    "evidence_coverage",
    "load_split",
    "ndcg_at_k",
    "parse_cited_sentences",
    "percentile",
    "precision_at_k",
    "query_metrics",
    "recall_at_k",
    "reciprocal_rank_at_k",
    "summarize_latency",
    "throughput",
    "unsupported_claim_rate",
    "validate_dataset",
]
