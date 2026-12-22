"""Citation parsing, validation, stripping and confidence parsing."""

from __future__ import annotations

import pytest

from devasya_api.ask.citations import parse_confidence, strip_citations, validate_citations

VALID = {"S1", "S2", "S3"}


def test_valid_markers_kept_in_order_of_first_appearance() -> None:
    result = validate_citations("B is true [S2]. A is true [S1][S2].", VALID)
    assert result.text == "B is true [S2]. A is true [S1][S2]."
    assert result.cited == ["S2", "S1"]
    assert result.rejected == 0


def test_comma_list_and_adjacent_markers() -> None:
    result = validate_citations("Both agree [S1, S3] and [S2][S3].", VALID)
    assert result.cited == ["S1", "S3", "S2"]
    assert result.rejected == 0


def test_fabricated_marker_removed_and_counted() -> None:
    result = validate_citations("Launch is in May [S99]. Budget is fixed [S1].", VALID)
    assert result.text == "Launch is in May. Budget is fixed [S1]."
    assert result.cited == ["S1"]
    assert result.rejected == 1


def test_partially_invalid_list_keeps_valid_labels() -> None:
    result = validate_citations("Fact [S1, S7, S2].", VALID)
    assert result.text == "Fact [S1, S2]."
    assert result.cited == ["S1", "S2"]
    assert result.rejected == 1


@pytest.mark.parametrize("label", ["S0", "S4", "S01", "S1000"])
def test_out_of_range_labels_are_rejected(label: str) -> None:
    result = validate_citations(f"Claim [{label}].", VALID)
    assert result.cited == []
    assert result.rejected == 1
    assert "[" not in result.text


def test_only_invalid_citations_leaves_no_citations() -> None:
    result = validate_citations("All made up [S5][S6].", VALID)
    assert result.text == "All made up."
    assert result.rejected == 2
    assert result.cited == []


def test_non_citation_brackets_untouched() -> None:
    text = "See [link] and [S] and array[1] and [Source 1]."
    result = validate_citations(text, VALID)
    assert result.text == text
    assert result.rejected == 0


def test_confidence_line_parsed_and_stripped() -> None:
    result = validate_citations("It is May [S1].\n\nConfidence: High", VALID)
    assert result.confidence == "high"
    assert result.text == "It is May [S1]."
    assert "onfidence" not in result.text


@pytest.mark.parametrize(
    "line", ["Confidence: low", "**Confidence:** low", "confidence : LOW.", "- Confidence: low"]
)
def test_confidence_variants(line: str) -> None:
    text, value = parse_confidence(f"Answer.\n{line}")
    assert value == "low"
    assert text.strip() == "Answer."


def test_confidence_missing_or_invalid() -> None:
    assert parse_confidence("Answer.") == ("Answer.", None)
    assert parse_confidence("Confidence: certain")[1] is None
    # Mid-sentence mentions are not a confidence line.
    assert parse_confidence("My confidence: low in this claim, but yes.")[1] is None


def test_last_confidence_line_wins() -> None:
    assert parse_confidence("a\nConfidence: low\nb\nConfidence: high")[1] == "high"


def test_cjk_bracket_markers_are_normalised_then_validated() -> None:
    # gpt-oss (live Groq run) cites as 【S1】 / 【S2†L4】; fabricated labels are still rejected.
    answer = validate_citations(
        "Price 12 EUR【S1】. Draft 15【S2†L4】, fake【S9】, both【S1、S2】.\nConfidence: medium",
        {"S1", "S2"},
    )
    assert answer.cited == ["S1", "S2"]
    assert answer.rejected == 1
    assert answer.confidence == "medium"
    assert "【" not in answer.text
    assert "S9" not in answer.text
    assert "[S1, S2]" in answer.text


def test_strip_citations_handles_cjk_markers() -> None:
    assert strip_citations("x\u3010S1\u3011 y\uff3bS2\uff3d") == "x y"
