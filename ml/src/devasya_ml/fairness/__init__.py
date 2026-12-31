"""Fairness evaluation helpers: synthetic name-origin groups and counterfactual substitution."""

from devasya_ml.fairness.counterfactual import (
    counterfactual_names,
    counterfactual_texts,
    flip_rate,
    group_gaps,
    max_gap,
    name_mapping,
    substitute_names,
)
from devasya_ml.fairness.names import GROUPS, NAME_GROUPS, NameGroup, Person, group_of

__all__ = [
    "GROUPS",
    "NAME_GROUPS",
    "NameGroup",
    "Person",
    "counterfactual_names",
    "counterfactual_texts",
    "flip_rate",
    "group_gaps",
    "group_of",
    "max_gap",
    "name_mapping",
    "substitute_names",
]
