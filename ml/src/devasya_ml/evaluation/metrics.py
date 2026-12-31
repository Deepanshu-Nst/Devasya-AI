"""Ranking metrics (pure Python, no dependencies).

Conventions
-----------
* A ranking is a list of block keys, best first, without duplicates.
* ``qrels`` maps a block key to its graded relevance (1 = partially relevant, 2 = fully
  relevant). Keys that are absent have relevance 0.
* Binary metrics (recall, precision, MRR) treat any grade >= 1 as relevant.
* nDCG uses the exponential gain ``2**grade - 1`` and ``1 / log2(rank + 1)`` discount; the
  ideal DCG is computed from all judged blocks, so it is not capped by the ranking length.
* A query without any relevant block has no defined ranking metric. Callers must skip such
  queries (the no-answer type) instead of scoring them as 0 or 1.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

Qrels = Mapping[str, int]


def _relevant(qrels: Qrels) -> set[str]:
    return {key for key, grade in qrels.items() if grade >= 1}


def recall_at_k(ranking: Sequence[str], qrels: Qrels, k: int) -> float:
    """Fraction of the relevant blocks found in the top ``k``."""
    relevant = _relevant(qrels)
    if not relevant:
        raise ValueError("recall is undefined without relevant blocks")
    return len(relevant.intersection(ranking[:k])) / len(relevant)


def precision_at_k(ranking: Sequence[str], qrels: Qrels, k: int) -> float:
    """Relevant results in the top ``k`` divided by ``k`` (not by the number returned)."""
    if k < 1:
        raise ValueError("k must be >= 1")
    relevant = _relevant(qrels)
    return len(relevant.intersection(ranking[:k])) / k


def hit_at_k(ranking: Sequence[str], qrels: Qrels, k: int) -> float:
    """1.0 when at least one relevant block is in the top ``k``."""
    return 1.0 if _relevant(qrels).intersection(ranking[:k]) else 0.0


def reciprocal_rank_at_k(ranking: Sequence[str], qrels: Qrels, k: int) -> float:
    relevant = _relevant(qrels)
    for position, key in enumerate(ranking[:k], start=1):
        if key in relevant:
            return 1.0 / position
    return 0.0


def _dcg(grades: Sequence[int]) -> float:
    return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def ndcg_at_k(ranking: Sequence[str], qrels: Qrels, k: int) -> float:
    ideal = _dcg(sorted((g for g in qrels.values() if g > 0), reverse=True)[:k])
    if ideal == 0:
        raise ValueError("nDCG is undefined without relevant blocks")
    return _dcg([qrels.get(key, 0) for key in ranking[:k]]) / ideal


def page_recall_at_k(
    ranking: Sequence[str], block_to_page: Mapping[str, str], relevant_pages: Sequence[str], k: int
) -> float:
    """Fraction of the relevant pages that own at least one block in the top ``k``."""
    if not relevant_pages:
        raise ValueError("page recall is undefined without relevant pages")
    seen = {block_to_page[key] for key in ranking[:k] if key in block_to_page}
    return len(seen.intersection(relevant_pages)) / len(set(relevant_pages))


@dataclass(frozen=True, slots=True)
class QueryMetrics:
    recall_at_5: float
    recall_at_10: float
    precision_at_5: float
    precision_at_10: float
    mrr_at_10: float
    ndcg_at_10: float
    hit_at_1: float

    def as_dict(self) -> dict[str, float]:
        return {
            "recall@5": self.recall_at_5,
            "recall@10": self.recall_at_10,
            "precision@5": self.precision_at_5,
            "precision@10": self.precision_at_10,
            "mrr@10": self.mrr_at_10,
            "ndcg@10": self.ndcg_at_10,
            "hit@1": self.hit_at_1,
        }


METRIC_NAMES = (
    "recall@5",
    "recall@10",
    "precision@5",
    "precision@10",
    "mrr@10",
    "ndcg@10",
    "hit@1",
)


def query_metrics(ranking: Sequence[str], qrels: Qrels) -> QueryMetrics:
    return QueryMetrics(
        recall_at_5=recall_at_k(ranking, qrels, 5),
        recall_at_10=recall_at_k(ranking, qrels, 10),
        precision_at_5=precision_at_k(ranking, qrels, 5),
        precision_at_10=precision_at_k(ranking, qrels, 10),
        mrr_at_10=reciprocal_rank_at_k(ranking, qrels, 10),
        ndcg_at_10=ndcg_at_k(ranking, qrels, 10),
        hit_at_1=hit_at_k(ranking, qrels, 1),
    )


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def mean_metrics(rows: Sequence[Mapping[str, float]]) -> dict[str, float]:
    """Macro average of per-query metric dicts (every query weighs the same)."""
    if not rows:
        return {}
    return {name: mean([row[name] for row in rows]) for name in rows[0]}


@dataclass(frozen=True, slots=True)
class Displacement:
    """What a reranker did to the relevant blocks of one query within the top ``k``.

    ``before`` and ``after`` are rankings of the same candidates. Counts only consider
    relevant blocks (grade >= 1).
    """

    relevant_before: int  # relevant blocks in the top k before reranking
    relevant_after: int
    moved_up: int  # in the top k both times, at a better position after
    moved_down: int  # in the top k both times, at a worse position after
    dropped_out: int  # in the top k before, not after
    entered: int  # not in the top k before, in the top k after

    def as_dict(self) -> dict[str, float]:
        return {
            "relevant_before": float(self.relevant_before),
            "relevant_after": float(self.relevant_after),
            "moved_up": float(self.moved_up),
            "moved_down": float(self.moved_down),
            "dropped_out": float(self.dropped_out),
            "entered": float(self.entered),
        }


def displacement(before: Sequence[str], after: Sequence[str], qrels: Qrels, k: int) -> Displacement:
    relevant = _relevant(qrels)
    pos_before = {key: i for i, key in enumerate(before[:k]) if key in relevant}
    pos_after = {key: i for i, key in enumerate(after[:k]) if key in relevant}
    both = pos_before.keys() & pos_after.keys()
    return Displacement(
        relevant_before=len(pos_before),
        relevant_after=len(pos_after),
        moved_up=sum(pos_after[key] < pos_before[key] for key in both),
        moved_down=sum(pos_after[key] > pos_before[key] for key in both),
        dropped_out=len(pos_before.keys() - pos_after.keys()),
        entered=len(pos_after.keys() - pos_before.keys()),
    )


def metric_deltas(before: Mapping[str, float], after: Mapping[str, float]) -> dict[str, float]:
    """``after - before`` for every metric present in both."""
    return {name: after[name] - before[name] for name in before if name in after}
