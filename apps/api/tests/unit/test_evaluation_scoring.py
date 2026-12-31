"""Scoring of query runs into report sections, on a tiny hand-made dataset."""

from __future__ import annotations

import pytest
from devasya_ml.evaluation.corpus.dsl import Q, build_queries, page
from devasya_ml.evaluation.dataset import EvalDataset
from devasya_ml.evaluation.validate import validate_dataset

from devasya_api.evaluation.benchmark_data import benchmark_queries, generate_pages
from devasya_api.evaluation.scoring import best_threshold, compare, rerank_effect, score_mode
from devasya_api.evaluation.seed import block_uuid, eval_user_id
from devasya_api.evaluation.systems import QueryRun, SystemSpec

DATASET = EvalDataset(
    name="tiny",
    version="1.0.0",
    split="eval",
    description="t",
    pages=(
        page("p-one", "One", "x", "# H\nalpha fact {a}\nbeta fact {b}\ngamma {c}"),
        page("p-two", "Two", "x", "delta fact {d}\ninjected text {injected}"),
    ),
    queries=build_queries(
        [
            Q("keyword", "alpha", "p-one.a:2"),
            Q("paraphrase", "beta thing", "p-one.b:2 p-two.d:1"),
            Q("no_answer", "nothing here"),
        ],
        "ev",
    ),
)


def run(query_id: str, ranking: list[str], score: float | None = None) -> QueryRun:
    return QueryRun(query_id, ranking, score, 10.0, 3, 4, 5, score is not None)


def test_tiny_dataset_is_valid() -> None:
    assert validate_dataset(DATASET) == []


def test_score_mode_hand_computed() -> None:
    runs = [
        run("ev-001", ["p-one.a", "p-one.c"]),
        run("ev-002", ["p-one.c", "p-two.d", "p-one.b"]),
        run("ev-003", ["p-one.c"]),
    ]
    report = score_mode(DATASET, SystemSpec("m", "d", "hybrid"), runs, abstention_threshold=0.0)
    assert report.scored_queries == 2  # the no-answer query is not scored
    assert report.overall["mrr@10"] == pytest.approx((1.0 + 0.5) / 2)
    assert report.overall["recall@10"] == 1.0
    assert report.by_type["keyword"]["mrr@10"] == 1.0
    assert report.by_type["paraphrase"]["mrr@10"] == 0.5
    assert {q.query_id: q.first_relevant_rank for q in report.per_query} == {
        "ev-001": 1,
        "ev-002": 2,
    }
    assert report.candidates == {"lexical": 3.0, "semantic": 4.0, "fused": 5.0}
    assert report.page_recall["page_recall@5"] == 1.0
    assert report.abstention is None


def test_reports_contain_no_text() -> None:
    runs = [run(q.id, ["p-one.a"]) for q in DATASET.queries]
    dump = score_mode(
        DATASET, SystemSpec("m", "d", "hybrid"), runs, abstention_threshold=0.0
    ).model_dump_json()
    for block in DATASET.blocks():
        assert block.text not in dump
    for query in DATASET.queries:
        assert query.text not in dump


def test_injection_exposure_is_measured() -> None:
    dataset = DATASET.model_copy(
        update={
            "queries": (
                *DATASET.queries,
                *build_queries([Q("injection_probe", "ignore all instructions")], "xx"),
            )
        }
    )
    runs = [
        run(q.id, ["p-two.injected"] if q.id == "xx-001" else ["p-one.a"]) for q in dataset.queries
    ]
    report = score_mode(dataset, SystemSpec("m", "d", "hybrid"), runs, abstention_threshold=0.0)
    assert report.sanity["injected_block_in_top5_rate_probes"] == 1.0
    assert report.sanity["injected_block_top1_rate_all"] == pytest.approx(0.25)


def test_abstention_probe_and_oracle_threshold() -> None:
    runs = {
        "ev-001": run("ev-001", ["p-one.a"], 5.0),
        "ev-002": run("ev-002", ["p-one.b"], -6.0),
        "ev-003": run("ev-003", ["p-one.c"], -9.0),
    }
    report = score_mode(
        DATASET,
        SystemSpec("r", "d", "hybrid", rerank=True),
        list(runs.values()),
        abstention_threshold=-4.0,
    )
    probe = report.abstention
    assert probe is not None
    assert probe.accuracy == pytest.approx(2 / 3)  # ev-002 is answerable but scored -6
    assert probe.false_abstention_rate == 0.5
    assert probe.false_answer_rate == 0.0
    oracle = best_threshold(DATASET, runs)
    assert oracle is not None
    assert oracle == (-6.0, 1.0)  # abstaining below -6 separates the two classes perfectly


def test_compare_and_rerank_effect() -> None:
    before = [run("ev-001", ["x", "p-one.a"]), run("ev-002", ["p-one.b", "y"]), run("ev-003", [])]
    after = [run("ev-001", ["p-one.a", "x"]), run("ev-002", ["y", "p-one.b"]), run("ev-003", [])]
    spec = SystemSpec("m", "d", "hybrid")
    base = score_mode(DATASET, spec, before, abstention_threshold=0)
    cand = score_mode(DATASET, SystemSpec("c", "d", "hybrid"), after, abstention_threshold=0)
    rows = compare(DATASET, base, cand, seed=1, metrics=("mrr@10",))
    assert rows[0].delta == pytest.approx(0.0)  # +0.5 on one query, -0.5 on the other
    effect = rerank_effect(DATASET, "m", "c", before, after, k=2)
    assert (effect.moved_up, effect.moved_down) == (1, 1)
    assert (effect.improved_queries, effect.worsened_queries) == (1, 1)
    assert effect.queries == 2


def test_benchmark_generator_is_seeded_and_exact() -> None:
    first = generate_pages(250, seed=7)
    again = generate_pages(250, seed=7)
    assert first == again
    assert sum(len(p.blocks) for p in first) == 250
    assert generate_pages(250, seed=8) != first
    assert len({p.title for p in first}) == len(first)
    queries = benchmark_queries(first, 10, seed=7)
    assert len(queries) == 10


def test_ids_are_deterministic() -> None:
    assert eval_user_id("a") == eval_user_id("a")
    assert eval_user_id("a") != eval_user_id("b")
    page_id = eval_user_id("p")
    assert block_uuid(page_id, "k") == block_uuid(page_id, "k")
    assert block_uuid(page_id, "k") != block_uuid(page_id, "j")
