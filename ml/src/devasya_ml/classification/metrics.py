"""Classification metrics (pure Python): accuracy, per-class P/R/F1, macro-F1, confusion
matrix and expected calibration error."""

from __future__ import annotations

from collections.abc import Sequence


def accuracy(y_true: Sequence[str], y_pred: Sequence[str]) -> float:
    _check(y_true, y_pred)
    return sum(t == p for t, p in zip(y_true, y_pred, strict=True)) / len(y_true)


def per_class(
    y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]
) -> dict[str, dict[str, float]]:
    """Precision, recall, F1 and support per label (0.0 where undefined)."""
    _check(y_true, y_pred)
    out: dict[str, dict[str, float]] = {}
    for label in labels:
        tp = sum(t == label and p == label for t, p in zip(y_true, y_pred, strict=True))
        fp = sum(t != label and p == label for t, p in zip(y_true, y_pred, strict=True))
        fn = sum(t == label and p != label for t, p in zip(y_true, y_pred, strict=True))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        out[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": float(tp + fn),
        }
    return out


def macro_f1(y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]) -> float:
    """Unweighted mean F1 over the labels that occur in ``y_true`` (absent labels have no
    defined recall; this matters for the imbalanced OOD set)."""
    present = [label for label in labels if label in set(y_true)]
    if not present:
        raise ValueError("no labels present")
    rows = per_class(y_true, y_pred, present)
    return sum(rows[label]["f1"] for label in present) / len(present)


def confusion(
    y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]
) -> dict[str, dict[str, int]]:
    """``matrix[true][predicted]`` counts."""
    _check(y_true, y_pred)
    matrix = {t: dict.fromkeys(labels, 0) for t in labels}
    for t, p in zip(y_true, y_pred, strict=True):
        matrix[t][p] += 1
    return matrix


def expected_calibration_error(
    confidences: Sequence[float], correct: Sequence[bool], bins: int = 15
) -> float:
    """Top-label ECE with equal-width bins: sum_b |B|/n * |acc(B) - conf(B)|."""
    if len(confidences) != len(correct) or not confidences:
        raise ValueError("need equally long, non-empty inputs")
    n = len(confidences)
    total = 0.0
    for b in range(bins):
        low, high = b / bins, (b + 1) / bins
        idx = [i for i, c in enumerate(confidences) if (low < c <= high) or (b == 0 and c == 0.0)]
        if not idx:
            continue
        acc = sum(correct[i] for i in idx) / len(idx)
        conf = sum(confidences[i] for i in idx) / len(idx)
        total += len(idx) / n * abs(acc - conf)
    return total


def summarize(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    confidences: Sequence[float],
    labels: Sequence[str],
) -> dict[str, object]:
    correct = [t == p for t, p in zip(y_true, y_pred, strict=True)]
    return {
        "examples": len(y_true),
        "accuracy": accuracy(y_true, y_pred),
        "macro_f1": macro_f1(y_true, y_pred, labels),
        "ece": expected_calibration_error(confidences, correct),
        "mean_confidence": sum(confidences) / len(confidences),
        "per_class": per_class(y_true, y_pred, labels),
        "confusion": confusion(y_true, y_pred, labels),
    }


def _check(y_true: Sequence[str], y_pred: Sequence[str]) -> None:
    if len(y_true) != len(y_pred) or not y_true:
        raise ValueError("need equally long, non-empty label sequences")
