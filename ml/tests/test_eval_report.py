# ruff: noqa: E501
from datetime import UTC, datetime

import pytest

from devasya_ml.evaluation.latency import summarize_latency
from devasya_ml.evaluation.render import render_markdown
from devasya_ml.evaluation.report import (
    Environment,
    EvaluationReport,
    ModeReport,
    RunConfig,
    is_valid_run_id,
)


def make_report() -> EvaluationReport:
    mode = ModeReport(
        name="lexical",
        description="d",
        scored_queries=2,
        overall={
            "recall@5": 0.5,
            "recall@10": 0.6,
            "mrr@10": 0.4,
            "ndcg@10": 0.45,
            "precision@5": 0.1,
        },
        by_type={"keyword": {"ndcg@10": 0.9, "recall@10": 1.0}},
        latency=summarize_latency([1.0, 2.0, 3.0]),
    )
    return EvaluationReport(
        run_id="retrieval-20260101T000000Z-abc1234",
        kind="retrieval",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        title="T",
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
    )


@pytest.mark.parametrize("value", ["a", "retrieval-20260101T000000Z-abc1234", "A_b-1"])
def test_valid_run_ids(value: str) -> None:
    assert is_valid_run_id(value)


@pytest.mark.parametrize("value", ["", "..", "../x", "a/b", "a.b", "-a", "a b", "x" * 101, "a\n"])
def test_invalid_run_ids(value: str) -> None:
    assert not is_valid_run_id(value)


def test_report_roundtrip_and_markdown() -> None:
    report = make_report()
    again = EvaluationReport.model_validate_json(report.model_dump_json())
    assert again == report
    markdown = render_markdown(report)
    assert "| lexical |" in markdown and "keyword" in markdown
