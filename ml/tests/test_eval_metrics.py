# ruff: noqa: E501
"""Hand-computed cases for the ranking and answer metrics."""

import math

import pytest

from devasya_ml.evaluation.answer import (
    AnswerSentence,
    abstention_correct,
    abstention_stats,
    citation_scores,
    evidence_coverage,
    parse_cited_sentences,
    split_sentences,
    unsupported_claim_rate,
)
from devasya_ml.evaluation.latency import percentile, summarize_latency, throughput
from devasya_ml.evaluation.metrics import (
    displacement,
    hit_at_k,
    mean_metrics,
    metric_deltas,
    ndcg_at_k,
    page_recall_at_k,
    precision_at_k,
    query_metrics,
    recall_at_k,
    reciprocal_rank_at_k,
)
from devasya_ml.evaluation.stats import paired_bootstrap_ci

QRELS = {"a": 2, "b": 1, "c": 2}
RANKING = ["x", "a", "y", "b", "z", "c", "q", "r", "s", "t"]


def test_recall() -> None:
    assert recall_at_k(RANKING, QRELS, 5) == pytest.approx(2 / 3)  # a, b in the top 5
    assert recall_at_k(RANKING, QRELS, 10) == 1.0
    assert recall_at_k(RANKING, QRELS, 1) == 0.0


def test_precision_divides_by_k_even_for_short_rankings() -> None:
    assert precision_at_k(RANKING, QRELS, 5) == pytest.approx(0.4)
    assert precision_at_k(["a"], QRELS, 5) == pytest.approx(0.2)


def test_reciprocal_rank_and_hit() -> None:
    assert reciprocal_rank_at_k(RANKING, QRELS, 10) == 0.5
    assert reciprocal_rank_at_k(["x", "y"], QRELS, 10) == 0.0
    assert reciprocal_rank_at_k(RANKING, {"c": 1}, 5) == 0.0  # c is at rank 6, outside @5
    assert hit_at_k(RANKING, QRELS, 1) == 0.0
    assert hit_at_k(RANKING, QRELS, 2) == 1.0


def test_ndcg_graded() -> None:
    # DCG   = 3/log2(3) + 1/log2(5) + 3/log2(7) = 1.89279 + 0.43068 + 1.06862 = 3.39209
    # IDCG  = 3/log2(2) + 3/log2(3) + 1/log2(4) = 3 + 1.89279 + 0.5            = 5.39279
    assert ndcg_at_k(RANKING, QRELS, 10) == pytest.approx(3.39209 / 5.39279, abs=1e-4)
    assert ndcg_at_k(["a", "c", "b"], QRELS, 10) == pytest.approx(
        (3 + 3 / math.log2(3) + 0.5) / 5.39279, abs=1e-4
    )
    assert ndcg_at_k(["c", "a", "b"], QRELS, 10) == pytest.approx(1.0)
    assert ndcg_at_k(["x"], QRELS, 10) == 0.0


def test_ndcg_ideal_is_not_capped_by_ranking_length() -> None:
    # One result of three relevant blocks: DCG 3, IDCG 5.39279.
    assert ndcg_at_k(["a"], QRELS, 10) == pytest.approx(3 / 5.39279, abs=1e-4)


def test_metrics_undefined_without_relevant_blocks() -> None:
    with pytest.raises(ValueError):
        recall_at_k(RANKING, {}, 5)
    with pytest.raises(ValueError):
        ndcg_at_k(RANKING, {}, 5)


def test_query_metrics_and_mean() -> None:
    first = query_metrics(["a", "b"], {"a": 2}).as_dict()
    second = query_metrics(["x", "a"], {"a": 2}).as_dict()
    assert first["mrr@10"] == 1.0 and second["mrr@10"] == 0.5
    averaged = mean_metrics([first, second])
    assert averaged["mrr@10"] == 0.75
    assert averaged["recall@5"] == 1.0
    assert metric_deltas({"m": 0.5, "n": 1.0}, {"m": 0.75}) == {"m": 0.25}


def test_page_recall() -> None:
    pages = {"a": "p1", "b": "p1", "c": "p2", "x": "p3"}
    assert page_recall_at_k(["x", "a", "c"], pages, ["p1", "p2"], 2) == 0.5
    assert page_recall_at_k(["x", "a", "c"], pages, ["p1", "p2"], 3) == 1.0


def test_displacement() -> None:
    qrels = {"a": 2, "b": 1, "c": 2}
    before = ["a", "x", "b", "c", "y"]  # top 4 holds a, b, c
    after = ["x", "b", "a", "y", "c"]  # c falls out, b up, a down
    result = displacement(before, after, qrels, 4)
    assert (result.relevant_before, result.relevant_after) == (3, 2)
    assert (result.moved_up, result.moved_down) == (1, 1)
    assert (result.dropped_out, result.entered) == (1, 0)
    reverse = displacement(after, before, qrels, 4)
    assert (reverse.entered, reverse.dropped_out) == (1, 0)


def test_percentile_linear_interpolation() -> None:
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 50) == 25.0
    assert percentile(values, 0) == 10.0
    assert percentile(values, 100) == 40.0
    assert percentile(values, 95) == pytest.approx(38.5)
    assert percentile([7.0], 95) == 7.0
    with pytest.raises(ValueError):
        percentile([], 50)
    summary = summarize_latency(values)
    assert (summary.p50_ms, summary.p95_ms, summary.max_ms, summary.count) == (25.0, 38.5, 40.0, 4)
    assert throughput(100, 4.0) == 25.0 and throughput(5, 0.0) == 0.0


def test_citation_scores() -> None:
    score = citation_scores(["a", "b", "z"], ["a", "b", "c", "d"])
    assert score.precision == pytest.approx(2 / 3)
    assert score.recall == 0.5
    assert score.f1 == pytest.approx(2 * (2 / 3) * 0.5 / ((2 / 3) + 0.5))
    assert citation_scores([], []).f1 == 1.0
    assert citation_scores(["a"], []).precision == 0.0
    assert citation_scores([], ["a"]).recall == 0.0


def test_abstention() -> None:
    assert abstention_correct(abstained=True, answerable=False)
    assert abstention_correct(abstained=False, answerable=True)
    assert not abstention_correct(abstained=True, answerable=True)
    stats = abstention_stats([(True, True), (False, True), (True, False), (False, False)])
    assert stats.accuracy == 0.5
    assert stats.false_abstention_rate == 0.5
    assert stats.false_answer_rate == 0.5


def test_unsupported_claims() -> None:
    answer = "Leave is 21 days [1]. Carryover is capped [2]. It is generous. Bogus [9]."
    sentences = parse_cited_sentences(answer, ["blk.a", "blk.b"])
    assert len(sentences) == 4
    assert sentences[0].citations == ("blk.a",)
    assert sentences[3].citations == ()  # marker outside the source list
    assert unsupported_claim_rate(sentences, {"blk.a", "blk.b"}) == 0.5
    assert unsupported_claim_rate(sentences, {"blk.a"}) == 0.75  # [2] is not a retrieved block
    assert unsupported_claim_rate([], {"x"}) == 0.0
    assert unsupported_claim_rate([AnswerSentence("s", ("k",))], {"k"}) == 0.0
    assert split_sentences("One. Two! Three?") == ["One.", "Two!", "Three?"]


def test_evidence_coverage() -> None:
    assert evidence_coverage(["a", "b"], ["a", "c"]) == 0.5
    assert evidence_coverage([], []) == 1.0


def test_paired_bootstrap_is_seeded_and_detects_a_shift() -> None:
    base = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    better = [v + 0.1 for v in base]
    one = paired_bootstrap_ci(base, better, seed=1)
    two = paired_bootstrap_ci(base, better, seed=1)
    assert one == two
    assert one.mean_delta == pytest.approx(0.1)
    assert one.low == pytest.approx(0.1) and one.excludes_zero
    noisy = paired_bootstrap_ci([0.0, 1.0, 0.0, 1.0], [1.0, 0.0, 1.0, 0.0], seed=2)
    assert not noisy.excludes_zero
    with pytest.raises(ValueError):
        paired_bootstrap_ci([], [], seed=1)
