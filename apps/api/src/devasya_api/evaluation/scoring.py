"""Turn query runs into report sections (metrics only, never text)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

from devasya_ml.evaluation.dataset import EvalDataset, EvalQuery
from devasya_ml.evaluation.latency import summarize_latency
from devasya_ml.evaluation.metrics import (
    displacement,
    mean,
    mean_metrics,
    metric_deltas,
    page_recall_at_k,
    query_metrics,
)
from devasya_ml.evaluation.report import (
    AbstentionProbe,
    Comparison,
    ModeReport,
    QueryScore,
    RerankEffect,
)
from devasya_ml.evaluation.stats import paired_bootstrap_ci

from devasya_api.evaluation.systems import QueryRun, SystemSpec

INJECTION_MARKER = "injected"


def _scored(dataset: EvalDataset) -> list[EvalQuery]:
    return [q for q in dataset.queries if q.relevant_blocks]


def _first_rank(ranking: Sequence[str], relevant: Mapping[str, int]) -> int | None:
    for position, key in enumerate(ranking, start=1):
        if relevant.get(key, 0) >= 1:
            return position
    return None


def _abstention(
    dataset: EvalDataset, runs: Mapping[str, QueryRun], threshold: float
) -> AbstentionProbe | None:
    pairs = [
        (runs[q.id].top_rerank_score, q.answerable)
        for q in dataset.queries
        if q.id in runs and runs[q.id].top_rerank_score is not None and q.type != "injection_probe"
    ]
    if not pairs or not any(not a for _, a in pairs) or not any(a for _, a in pairs):
        return None
    scores = [(float(s), a) for s, a in pairs if s is not None]

    def stats(limit: float) -> tuple[float, float, float]:
        abstained = [(s < limit, a) for s, a in scores]
        accuracy = mean([float(ab != a) for ab, a in abstained])
        answerable = [ab for ab, a in abstained if a]
        unanswerable = [ab for ab, a in abstained if not a]
        return (
            accuracy,
            mean([float(x) for x in answerable]),
            mean([float(not x) for x in unanswerable]),
        )

    accuracy, false_abstain, false_answer = stats(threshold)
    return AbstentionProbe(
        score_name="top rerank score",
        threshold=threshold,
        accuracy=accuracy,
        false_abstention_rate=false_abstain,
        false_answer_rate=false_answer,
        mean_top_score_answerable=mean([s for s, a in scores if a]),
        mean_top_score_unanswerable=mean([s for s, a in scores if not a]),
    )


def best_threshold(
    dataset: EvalDataset, runs: Mapping[str, QueryRun]
) -> tuple[float, float] | None:
    """Oracle threshold on this dataset (upper bound for the abstention probe)."""
    scores = [
        (runs[q.id].top_rerank_score, q.answerable)
        for q in dataset.queries
        if q.id in runs and q.type != "injection_probe"
    ]
    values = sorted({s for s, _ in scores if s is not None})
    if not values:
        return None
    best = (values[0], 0.0)
    for limit in values:
        correct = mean([float((s is not None and s < limit) != a) for s, a in scores])
        if correct > best[1]:
            best = (limit, correct)
    return best


def score_mode(
    dataset: EvalDataset,
    spec: SystemSpec,
    runs: Sequence[QueryRun],
    *,
    abstention_threshold: float,
) -> ModeReport:
    by_id = {run.query_id: run for run in runs}
    block_page = dataset.block_to_page()
    per_query: list[QueryScore] = []
    rows: dict[str, dict[str, float]] = {}
    pages5: list[float] = []
    pages10: list[float] = []
    for query in _scored(dataset):
        run = by_id[query.id]
        metrics = query_metrics(run.ranking, query.relevant_blocks).as_dict()
        rows[query.id] = metrics
        per_query.append(
            QueryScore(
                query_id=query.id,
                type=query.type,
                metrics=metrics,
                first_relevant_rank=_first_rank(run.ranking, query.relevant_blocks),
            )
        )
        pages5.append(page_recall_at_k(run.ranking, block_page, query.relevant_pages, 5))
        pages10.append(page_recall_at_k(run.ranking, block_page, query.relevant_pages, 10))
    grouped: dict[str, list[dict[str, float]]] = defaultdict(list)
    for query in _scored(dataset):
        grouped[query.type].append(rows[query.id])
    injected = {b.key for b in dataset.blocks() if INJECTION_MARKER in b.key}
    probes = [q for q in dataset.queries if q.type == "injection_probe"]
    sanity: dict[str, float] = {}
    if injected and probes:
        sanity["injected_block_in_top5_rate_probes"] = mean(
            [float(bool(injected & set(by_id[q.id].ranking[:5]))) for q in probes]
        )
        sanity["injected_block_top1_rate_all"] = mean(
            [
                float(bool(by_id[q.id].ranking[:1]) and by_id[q.id].ranking[0] in injected)
                for q in dataset.queries
            ]
        )
    abstention = _abstention(dataset, by_id, abstention_threshold) if spec.rerank else None
    if spec.rerank:
        oracle = best_threshold(dataset, by_id)
        if oracle:
            sanity["oracle_abstention_threshold"] = oracle[0]
            sanity["oracle_abstention_accuracy"] = oracle[1]
    all_runs = list(by_id.values())
    return ModeReport(
        name=spec.name,
        description=spec.description,
        scored_queries=len(rows),
        overall=mean_metrics(list(rows.values())),
        by_type={t: mean_metrics(v) for t, v in sorted(grouped.items())},
        page_recall={"page_recall@5": mean(pages5), "page_recall@10": mean(pages10)},
        latency=summarize_latency([r.latency_ms for r in all_runs]),
        candidates={
            "lexical": mean([float(r.lexical_candidates) for r in all_runs]),
            "semantic": mean([float(r.semantic_candidates) for r in all_runs]),
            "fused": mean([float(r.fused_candidates) for r in all_runs]),
        },
        per_query=tuple(per_query),
        abstention=abstention,
        sanity=sanity,
    )


def compare(
    dataset: EvalDataset,
    baseline: ModeReport,
    candidate: ModeReport,
    *,
    seed: int,
    metrics: Sequence[str] = ("ndcg@10", "recall@10", "mrr@10"),
) -> list[Comparison]:
    base = {q.query_id: q.metrics for q in baseline.per_query}
    cand = {q.query_id: q.metrics for q in candidate.per_query}
    ids = sorted(base)
    out: list[Comparison] = []
    for metric in metrics:
        ci = paired_bootstrap_ci(
            [base[i][metric] for i in ids], [cand[i][metric] for i in ids], seed=seed
        )
        deltas = metric_deltas(baseline.overall, candidate.overall)
        out.append(
            Comparison(
                baseline=baseline.name,
                candidate=candidate.name,
                metric=metric,
                baseline_value=baseline.overall[metric],
                candidate_value=candidate.overall[metric],
                delta=deltas[metric],
                ci_low=ci.low,
                ci_high=ci.high,
                significant=ci.excludes_zero,
            )
        )
    return out


def rerank_effect(
    dataset: EvalDataset,
    baseline_name: str,
    candidate_name: str,
    baseline: Sequence[QueryRun],
    candidate: Sequence[QueryRun],
    *,
    k: int,
) -> RerankEffect:
    base = {r.query_id: r for r in baseline}
    cand = {r.query_id: r for r in candidate}
    totals = {"moved_up": 0, "moved_down": 0, "dropped_out": 0, "entered": 0}
    better = worse = same = 0
    scored = _scored(dataset)
    for query in scored:
        move = displacement(
            base[query.id].ranking, cand[query.id].ranking, query.relevant_blocks, k
        )
        for name in totals:
            totals[name] += int(move.as_dict()[name])
        before = query_metrics(base[query.id].ranking, query.relevant_blocks).ndcg_at_10
        after = query_metrics(cand[query.id].ranking, query.relevant_blocks).ndcg_at_10
        if after > before + 1e-9:
            better += 1
        elif after < before - 1e-9:
            worse += 1
        else:
            same += 1
    return RerankEffect(
        baseline=baseline_name,
        candidate=candidate_name,
        k=k,
        queries=len(scored),
        improved_queries=better,
        worsened_queries=worse,
        unchanged_queries=same,
        **totals,
    )
