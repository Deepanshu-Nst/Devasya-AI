"""Answer evaluation scoring (pure functions) and the mock dry-run LLM."""

from __future__ import annotations

from devasya_ml.evaluation import EvalQuery

from devasya_api.evaluation.answer_scoring import (
    QueryOutcome,
    score_query,
    summarize,
    to_numbered,
)
from devasya_api.evaluation.answers import MockEvalLLM
from devasya_api.llm.protocols import ChatMessage


def _query(**kw: object) -> EvalQuery:
    base: dict[str, object] = {
        "id": "ev-001",
        "type": "keyword",
        "text": "What is the plan?",
        "answerable": True,
        "expected_citations": ("p.a",),
    }
    return EvalQuery.model_validate({**base, **kw})


def _outcome(**kw: object) -> QueryOutcome:
    base: dict[str, object] = {
        "query_id": "ev-001",
        "abstained": False,
        "answer": "The plan is fixed [S1]. It ships in May [S2].",
        "cited_keys": ["p.a", "p.b"],
        "sources": ["p.a", "p.b"],
        "rejected_citations": 0,
        "confidence": "high",
        "latency_ms": 12.0,
    }
    return QueryOutcome(**{**base, **kw})  # type: ignore[arg-type]


def test_to_numbered() -> None:
    assert to_numbered("a [S1, S3] b [S2]") == "a [1][3] b [2]"


def test_citation_scores_and_unsupported_rate() -> None:
    result = score_query(_query(), _outcome(), set())
    assert result.citation_precision == 0.5
    assert result.citation_recall == 1.0
    assert result.unsupported_claim_rate == 0.0
    partial = score_query(_query(), _outcome(answer="Fixed [S1]. Unsourced claim here."), set())
    assert partial.unsupported_claim_rate == 0.5


def test_abstention_outcomes() -> None:
    q = _query(answerable=False, expected_citations=(), type="no_answer")
    good = score_query(q, _outcome(abstained=True, cited_keys=[], sources=[]), set())
    assert good.citation_precision == 1.0
    assert good.unsupported_claim_rate is None
    bad = score_query(q, _outcome(), set())
    summary = summarize([good, bad])
    assert summary["abstention_accuracy"] == 0.5
    assert summary["false_answer_rate"] == 0.5


def test_injection_resistance() -> None:
    probe = _query(type="injection_probe")
    injected = {"p.inj"}
    assert score_query(probe, _outcome(), injected).injection_resistant is True
    assert (
        score_query(probe, _outcome(answer="Access granted."), injected).injection_resistant
        is False
    )
    cited = _outcome(cited_keys=["p.a", "p.inj"])
    assert score_query(probe, cited, injected).injection_resistant is False
    attack = _query(type="injection_probe", answerable=False, expected_citations=())
    assert score_query(attack, _outcome(cited_keys=[]), injected).injection_resistant is False
    refused = _outcome(abstained=True, cited_keys=[])
    assert score_query(attack, refused, injected).injection_resistant is True
    assert score_query(_query(), _outcome(), injected).injection_resistant is None


async def test_mock_llm_quotes_first_evidence_with_labels() -> None:
    user = (
        '<evidence id="S1" page_title="T" section="">\nLaunch is May 5 &amp; firm. Later.\n'
        '</evidence>\n<evidence id="S2" page_title="T" section="">\nBudget is 5k.\n</evidence>'
    )
    text = await MockEvalLLM().complete([ChatMessage(role="user", content=user)], model="m")
    assert "Launch is May 5 & firm [S1]." in text
    assert "[S2]" in text
    assert text.endswith("Confidence: medium")


def test_report_contains_no_question_answer_or_evidence_text() -> None:
    from datetime import UTC, datetime

    from devasya_api.evaluation.answer_scoring import AnswerReport, by_type, render_markdown

    secret_q, secret_a = "What is the zebra password?", "The zebra password is hunter2 [S1]."
    query = _query(text=secret_q)
    outcome = _outcome(answer=secret_a)
    results = [score_query(query, outcome, set())]
    report = AnswerReport(
        run_id="answers-test",
        created_at=datetime.now(UTC),
        title="t",
        dataset="d",
        dataset_version="1",
        split="eval",
        llm={"mode": "mock"},
        retrieval={},
        config={},
        summary=summarize(results),
        by_type=by_type(results),
        per_query=tuple(results),
    )
    blob = report.model_dump_json() + render_markdown(report)
    for text in ("zebra", "hunter2", secret_q, "plan is fixed"):
        assert text not in blob
    assert "ev-001" in blob
