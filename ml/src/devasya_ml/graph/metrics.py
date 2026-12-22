"""Link-prediction metrics (pure Python): ROC-AUC, average precision, Hits@K, MRR."""

from __future__ import annotations

from collections.abc import Sequence


def roc_auc(pos: Sequence[float], neg: Sequence[float]) -> float:
    """Probability that a random positive outscores a random negative (ties count 1/2)."""
    if not pos or not neg:
        raise ValueError("need positives and negatives")
    scored = sorted([(s, 1) for s in pos] + [(s, 0) for s in neg])
    rank_sum = 0.0
    i = 0
    while i < len(scored):
        j = i
        while j < len(scored) and scored[j][0] == scored[i][0]:
            j += 1
        mid_rank = (i + 1 + j) / 2  # average 1-based rank of the tie block
        rank_sum += mid_rank * sum(label for _, label in scored[i:j])
        i = j
    n_pos, n_neg = len(pos), len(neg)
    return (rank_sum - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def average_precision(pos: Sequence[float], neg: Sequence[float]) -> float:
    """Mean precision at each positive, scores sorted descending (ties: negatives first,
    a pessimistic convention so constant scorers get no credit)."""
    if not pos:
        raise ValueError("need positives")
    scored = sorted([(s, 0) for s in neg] + [(s, 1) for s in pos], key=lambda x: (-x[0], x[1]))
    hits, total = 0, 0.0
    for rank, (_, label) in enumerate(scored, start=1):
        if label:
            hits += 1
            total += hits / rank
    return total / len(pos)


def rank_of_positive(pos_score: float, neg_scores: Sequence[float]) -> float:
    """1-based rank of the positive among its negatives (ties: average position)."""
    higher = sum(s > pos_score for s in neg_scores)
    ties = sum(s == pos_score for s in neg_scores)
    return 1 + higher + ties / 2


def hits_and_mrr(ranks: Sequence[float], ks: Sequence[int] = (10, 20)) -> dict[str, float]:
    if not ranks:
        raise ValueError("no ranks")
    out = {f"hits@{k}": sum(r <= k for r in ranks) / len(ranks) for k in ks}
    out["mrr"] = sum(1 / r for r in ranks) / len(ranks)
    return out
