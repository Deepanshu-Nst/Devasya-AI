"""Normalization and entity-resolution scoring (pure)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from devasya_api.graph.resolve import NodeCandidate, best_match, score_match
from devasya_api.graph.text import normalize_name, trigram_similarity


@pytest.mark.parametrize(
    ("raw", "etype", "expected"),
    [
        ("Dr. Marta Lindqvist", "person", "marta lindqvist"),
        ("Marta Lindqvist's", "person", "marta lindqvist"),
        ("MARTA   LINDQVIST", "person", "marta lindqvist"),
        ("Lumora Robotics Inc.", "organization", "lumora robotics"),
        ("Lumora Robotics B.V.", "organization", "lumora robotics"),
        ("Lumora Robotics Inc.", "project", "lumora robotics inc"),
        ("NATS-JetStream", "tool", "nats jetstream"),
        ("\uff26\uff55\uff4c\uff4c", None, "full"),
        ("Mr", "person", "mr"),
    ],
)
def test_normalize_name(raw: str, etype: str | None, expected: str) -> None:
    assert normalize_name(raw, etype) == expected


def test_trigram_similarity_matches_pg_trgm_definition() -> None:
    assert trigram_similarity("word", "word") == 1.0
    assert trigram_similarity("abc", "xyz") == 0.0
    # pg_trgm: similarity('voltcore', 'voltcore cells') = 0.6
    assert round(trigram_similarity("voltcore", "voltcore cells"), 2) == 0.6


def _cand(
    name: str, *, aliases: tuple[str, ...] = (), embedding: float | None = None
) -> NodeCandidate:
    return NodeCandidate(
        id=uuid4(),
        name=name,
        normalized_name=normalize_name(name),
        aliases=aliases,
        embedding=embedding,
    )


def test_exact_alias_initial_and_partial_rules() -> None:
    assert score_match("person", "marta lindqvist", _cand("Marta Lindqvist")).score == 1.0
    alias = score_match("person", "Marta L", _cand("Marta Lindqvist", aliases=("Marta L",)))
    assert alias.score == 0.98
    assert alias.reasons["rule"] == "known alias"
    initial = score_match("person", "M. Lindqvist", _cand("Marta Lindqvist"))
    assert initial.score == 0.93
    assert "initial" in initial.reasons["rule"]
    partial = score_match("person", "Lindqvist", _cand("Marta Lindqvist"))
    assert partial.score == 0.8
    contained = score_match("organization", "Harborline", _cand("Harborline Freight"))
    assert contained.score == 0.8
    other = score_match("person", "Mark Lindgren", _cand("Marta Lindqvist"))
    assert other.score < 0.75
    assert "trigram" in other.reasons


def test_embedding_cosine_is_combined_with_trigram() -> None:
    low = score_match("tool", "Postgres", _cand("PostgreSQL"))
    high = score_match("tool", "Postgres", _cand("PostgreSQL", embedding=0.98))
    assert high.score > low.score
    assert high.reasons["embedding_cosine"] == 0.98
    assert "name-embedding" in high.reasons["rule"]


def test_best_match_orders_by_score() -> None:
    candidates = [_cand("Ines Duarte"), _cand("Ines Duarte-Silva"), _cand("Priya Raman")]
    match = best_match("person", "Ines Duarte", candidates)
    assert match is not None
    assert match[0].name == "Ines Duarte"
    assert match[1].score == 1.0
    assert best_match("person", "x", []) is None
