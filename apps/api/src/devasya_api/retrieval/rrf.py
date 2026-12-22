"""Reciprocal Rank Fusion (pure, deterministic)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class FusedItem:
    block_id: UUID
    score: float
    ranks: Mapping[str, int]  # ranker name -> 1-based rank (only rankers that returned it)


def reciprocal_rank_fusion(
    rankings: Mapping[str, Sequence[UUID]], *, k: int = 60
) -> list[FusedItem]:
    """Fuse ranked id lists: ``score = sum(1 / (k + rank))`` with 1-based ranks.

    * Each list is ranked by position; a repeated id keeps its first (best) position.
    * Ids missing from a list simply contribute nothing for that list.
    * Output order: score descending, ties broken by ``block_id`` ascending, so the result
      does not depend on dict ordering or input list order across rankers.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    ranks: dict[UUID, dict[str, int]] = {}
    for name in sorted(rankings):
        seen: set[UUID] = set()
        position = 0
        for block_id in rankings[name]:
            if block_id in seen:
                continue
            seen.add(block_id)
            position += 1
            ranks.setdefault(block_id, {})[name] = position
    items = [
        FusedItem(
            block_id=block_id,
            # Summed in sorted ranker order so floating point results are reproducible.
            score=sum(1.0 / (k + rank) for _, rank in sorted(per_ranker.items())),
            ranks=per_ranker,
        )
        for block_id, per_ranker in ranks.items()
    ]
    items.sort(key=lambda item: (-item.score, item.block_id.int))
    return items
