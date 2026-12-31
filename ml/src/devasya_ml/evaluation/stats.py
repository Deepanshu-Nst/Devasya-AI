"""Seeded paired bootstrap for metric differences between two systems."""

from __future__ import annotations

import random
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict


class BootstrapCI(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    mean_delta: float
    low: float
    high: float
    resamples: int

    @property
    def excludes_zero(self) -> bool:
        return self.low > 0 or self.high < 0


def paired_bootstrap_ci(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    seed: int,
    resamples: int = 2000,
    confidence: float = 0.95,
) -> BootstrapCI:
    """Percentile CI of ``mean(candidate - baseline)`` over per-query values."""
    if len(baseline) != len(candidate) or not baseline:
        raise ValueError("need two non-empty, equally long samples")
    diffs = [c - b for b, c in zip(baseline, candidate, strict=True)]
    rng = random.Random(seed)  # noqa: S311 - not security related
    n = len(diffs)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    tail = (1 - confidence) / 2
    low = means[int(tail * resamples)]
    high = means[min(resamples - 1, int((1 - tail) * resamples))]
    return BootstrapCI(mean_delta=sum(diffs) / n, low=low, high=high, resamples=resamples)
