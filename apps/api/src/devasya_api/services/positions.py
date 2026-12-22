"""Sibling ordering with gaps. Pure functions; the caller holds the workspace tree lock."""

from __future__ import annotations

from dataclasses import dataclass

STEP = 1024


@dataclass(frozen=True)
class PositionPlan:
    """Position for the inserted page, plus new positions for *all* siblings if renumbered.

    ``renumbered`` has one entry per existing sibling, in their current order.
    """

    position: int
    renumbered: list[int] | None = None


def plan_position(sibling_positions: list[int], index: int) -> PositionPlan:
    """Place a page so it ends up at ``index`` among siblings ordered by (position, id).

    Uses the midpoint between neighbours. When no integer gap remains, every sibling is
    renumbered with step :data:`STEP` and the new page takes its slot.
    """
    if not 0 <= index <= len(sibling_positions):
        raise ValueError("index out of range")
    previous = sibling_positions[index - 1] if index > 0 else None
    following = sibling_positions[index] if index < len(sibling_positions) else None
    if previous is None and following is None:
        return PositionPlan(STEP)
    if following is None:
        assert previous is not None  # noqa: S101
        return PositionPlan(previous + STEP)
    if previous is None:
        return PositionPlan(following - STEP)
    if following - previous >= 2:
        return PositionPlan(previous + (following - previous) // 2)
    renumbered = [(i + 1 if i < index else i + 2) * STEP for i in range(len(sibling_positions))]
    return PositionPlan((index + 1) * STEP, renumbered)
