"""Latency percentiles and throughput (pure Python)."""

from __future__ import annotations

import math
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict


def percentile(values: Sequence[float], p: float) -> float:
    """Percentile ``p`` in [0, 100] with linear interpolation (NumPy's default method)."""
    if not values:
        raise ValueError("no values")
    if not 0 <= p <= 100:
        raise ValueError("p must be within [0, 100]")
    ordered = sorted(values)
    rank = (len(ordered) - 1) * p / 100
    low, high = math.floor(rank), math.ceil(rank)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


class LatencySummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    count: int
    mean_ms: float
    p50_ms: float
    p95_ms: float
    max_ms: float


def summarize_latency(values_ms: Sequence[float]) -> LatencySummary:
    if not values_ms:
        return LatencySummary(count=0, mean_ms=0, p50_ms=0, p95_ms=0, max_ms=0)
    return LatencySummary(
        count=len(values_ms),
        mean_ms=round(sum(values_ms) / len(values_ms), 3),
        p50_ms=round(percentile(values_ms, 50), 3),
        p95_ms=round(percentile(values_ms, 95), 3),
        max_ms=round(max(values_ms), 3),
    )


def throughput(items: int, elapsed_seconds: float) -> float:
    """Items per second; 0.0 for a zero duration."""
    return items / elapsed_seconds if elapsed_seconds > 0 else 0.0
