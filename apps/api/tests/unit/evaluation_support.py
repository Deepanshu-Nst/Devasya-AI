"""Report fixtures for the evaluation dashboard tests (aggregate numbers only)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from devasya_ml.evaluation.latency import summarize_latency
from devasya_ml.evaluation.report import (
    DatasetRef,
    Environment,
    EvaluationReport,
    ModeReport,
    RunConfig,
)


def make_report(run_id: str, day: int = 1) -> EvaluationReport:
    mode = ModeReport(
        name="hybrid",
        description="d",
        scored_queries=2,
        overall={"ndcg@10": 0.5, "recall@10": 0.6, "mrr@10": 0.4},
        by_type={"keyword": {"ndcg@10": 0.9}},
        latency=summarize_latency([1.0, 2.0]),
    )
    return EvaluationReport(
        run_id=run_id,
        kind="retrieval",
        created_at=datetime(2026, 7, day, tzinfo=UTC),
        title="Retrieval ablation",
        dataset=DatasetRef(
            name="workspace-eval",
            version="1.0.0",
            split="eval",
            content_sha256="0" * 64,
            num_queries=2,
            num_pages=1,
            num_blocks=2,
        ),
        config=RunConfig(
            seed=1,
            top_k=10,
            lexical_candidates=50,
            semantic_candidates=50,
            rrf_k=60,
            rerank_candidates=30,
        ),
        environment=Environment(
            hardware="h", os="o", python="3.12", git_sha="abc1234", git_dirty=False
        ),
        modes=(mode,),
        summary={"best_mode": "hybrid", "best_ndcg@10": 0.5},
    )


def write_report(root: Path, run_id: str, day: int = 1) -> None:
    folder = root / run_id
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(make_report(run_id, day).model_dump_json())
