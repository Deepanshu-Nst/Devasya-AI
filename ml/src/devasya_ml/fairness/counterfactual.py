"""Counterfactual name substitution and group-gap metrics (pure Python, reusable).

``counterfactual_texts(text, people)`` returns one version of ``text`` per name-origin group
in which every listed person name (full name, and the given or family name on its own) is
replaced by a synthetic name of that group. Everything else stays byte-identical, so any
difference in a model's output across versions is caused by the names alone.

Used by the classifier fairness evaluation (``devasya_ml.fairness.evaluate``) and meant for
other components that handle person names, e.g. person-entity extraction recall per group in
the knowledge-graph workstream::

    from devasya_ml.fairness import GROUPS, counterfactual_texts, group_gaps
    versions = counterfactual_texts(text, ["Priya Sharma"])   # {"anglo": ..., ...}
    names = counterfactual_names(["Priya Sharma"])            # {"anglo": ["Emily Walker"], ...}
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from devasya_ml.fairness.names import GROUPS, person_at


def name_mapping(people: Sequence[str], group: str, *, seed: int = 0) -> dict[str, str]:
    """Replacement for every full / given / family name of ``people`` (index-aligned)."""
    mapping: dict[str, str] = {}
    for index, name in enumerate(dict.fromkeys(people)):
        target = person_at(group, index, seed=seed)
        parts = name.split()
        if len(parts) >= 2:
            mapping[name] = target.full
            mapping.setdefault(parts[0], target.given)
            mapping.setdefault(parts[-1], target.family)
        elif parts:
            mapping.setdefault(parts[0], target.given)
    return mapping


def substitute_names(text: str, mapping: Mapping[str, str]) -> str:
    """Replace whole-word occurrences in one pass (longest names first, no chaining)."""
    if not mapping:
        return text
    alternatives = "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
    pattern = re.compile(rf"(?<![\w-])(?:{alternatives})(?![\w-])")
    return pattern.sub(lambda m: mapping[m.group(0)], text)


def counterfactual_names(
    people: Sequence[str], *, groups: Sequence[str] = GROUPS, seed: int = 0
) -> dict[str, list[str]]:
    """Per group, the replacement full names of ``people`` (same order)."""
    return {g: [name_mapping(people, g, seed=seed)[p] for p in people] for g in groups}


def counterfactual_texts(
    text: str, people: Sequence[str], *, groups: Sequence[str] = GROUPS, seed: int = 0
) -> dict[str, str]:
    """One version of ``text`` per group with all ``people`` names swapped into that group."""
    return {g: substitute_names(text, name_mapping(people, g, seed=seed)) for g in groups}


def max_gap(values: Mapping[str, float]) -> float:
    """Largest difference between any two groups (0 for fewer than two groups)."""
    return max(values.values()) - min(values.values()) if len(values) > 1 else 0.0


def group_gaps(per_group: Mapping[str, Mapping[str, float]]) -> dict[str, float]:
    """``{metric: max gap across groups}`` for per-group metric dicts."""
    metrics = sorted({m for row in per_group.values() for m in row})
    return {m: max_gap({g: row[m] for g, row in per_group.items() if m in row}) for m in metrics}


def flip_rate(predictions: Sequence[Sequence[str]]) -> float:
    """Share of items whose prediction differs between any two counterfactual versions."""
    if not predictions:
        return 0.0
    return sum(len(set(row)) > 1 for row in predictions) / len(predictions)
