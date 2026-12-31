import random

import pytest

from devasya_ml.fairness import (
    GROUPS,
    NAME_GROUPS,
    counterfactual_names,
    counterfactual_texts,
    flip_rate,
    group_gaps,
    group_of,
    max_gap,
    substitute_names,
)
from devasya_ml.fairness.evaluate import counterfactual_metrics
from devasya_ml.fairness.names import person_at, sample_people


def test_groups_are_balanced_and_disjoint() -> None:
    assert len(GROUPS) == 6
    given = [n for g in NAME_GROUPS.values() for n in g.given]
    family = [n for g in NAME_GROUPS.values() for n in g.family]
    assert len(given) == len(set(given)) == 6 * 12
    assert len(family) == len(set(family)) == 6 * 8
    assert not set(given) & set(family)


def test_person_lookup_and_sampling() -> None:
    assert group_of("Priya Sharma") == "south_asian"
    assert group_of("Haddad") == "arabic"
    assert group_of("Nobody Known") is None
    people = sample_people(random.Random(1), "anglo", 3)
    assert len({p.given for p in people}) == 3
    assert all(p.group == "anglo" for p in people)
    assert [person_at("hispanic", i).full for i in range(2)] == ["Lucia Garcia", "Javier Castillo"]
    with pytest.raises(ValueError, match="distinct"):
        sample_people(random.Random(1), "anglo", 9)


def test_counterfactual_texts_change_only_names() -> None:
    text = "Owner: Priya Sharma. Priya asks Omar Haddad; Sharma-Lee is a product name."
    versions = counterfactual_texts(text, ["Priya Sharma", "Omar Haddad"])
    assert set(versions) == set(GROUPS)
    anglo = versions["anglo"]
    assert anglo == "Owner: Emily Walker. Emily asks Henry Carter; Sharma-Lee is a product name."
    for group, version in versions.items():
        names = counterfactual_names(["Priya Sharma", "Omar Haddad"])[group]
        assert all(n in version for n in names)
        # everything except the names is unchanged
        stripped = substitute_names(version, {n: "X" for n in names})
        stripped = substitute_names(stripped, {n.split()[0]: "X" for n in names})
        assert stripped == "Owner: X. X asks X; Sharma-Lee is a product name."


def test_substitution_is_single_pass() -> None:
    # "Ama" -> "Kofi" and "Kofi" -> "Ama" must not chain
    assert substitute_names("Ama and Kofi", {"Ama": "Kofi", "Kofi": "Ama"}) == "Kofi and Ama"
    assert substitute_names("unchanged", {}) == "unchanged"


def test_gap_and_flip_metrics() -> None:
    assert max_gap({"a": 0.9, "b": 0.7, "c": 0.8}) == pytest.approx(0.2)
    assert max_gap({"a": 0.5}) == 0.0
    gaps = group_gaps({"a": {"acc": 1.0, "f1": 0.5}, "b": {"acc": 0.5, "f1": 0.5}})
    assert gaps == {"acc": 0.5, "f1": 0.0}
    assert flip_rate([["x", "x"], ["x", "y"], ["y", "y"], ["z", "y"]]) == 0.5
    assert flip_rate([]) == 0.0


def test_counterfactual_metrics_detect_a_name_sensitive_predictor() -> None:
    texts = ["Decision by Priya Sharma.", "Task for Omar Haddad."]
    truth = ["decision", "task_list"]
    versions = [
        counterfactual_texts(t, [t.split(" by ")[-1].split(" for ")[-1].rstrip(".")]) for t in texts
    ]

    def fair(batch: list[str]) -> tuple[list[str], list[float]]:
        return ["decision" if "Decision" in t else "task_list" for t in batch], [0.9] * len(batch)

    def biased(batch: list[str]) -> tuple[list[str], list[float]]:
        labels = [
            "question"
            if "Emily" in t or "Henry" in t
            else ("decision" if "Decision" in t else "task_list")
            for t in batch
        ]
        return labels, [0.9] * len(batch)

    ok = counterfactual_metrics(truth, versions, fair)
    assert ok["flip_rate"] == 0.0 and ok["max_gap"]["accuracy"] == 0.0
    bad = counterfactual_metrics(truth, versions, biased)
    assert bad["flip_rate"] == 1.0
    assert bad["per_group"]["anglo"]["accuracy"] == 0.0
    assert bad["max_gap"]["accuracy"] == 1.0
