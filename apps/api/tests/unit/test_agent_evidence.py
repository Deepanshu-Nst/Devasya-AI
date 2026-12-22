"""Evidence extraction: citations come only from what tools actually retrieved."""

from __future__ import annotations

from uuid import uuid4

from devasya_api.agents.evidence import MAX_EVIDENCE, extract_evidence, to_citations


def hit(excerpt: str = "Fusion merges rankings.", **kw: object) -> dict[str, object]:
    return {
        "page_id": str(uuid4()),
        "page_title": "Roadmap",
        "excerpt": excerpt,
        "route": "/p/x",
        "heading_path": ["Plan"],
        **kw,
    }


def test_labels_are_assigned_in_retrieval_order_not_taken_from_tools() -> None:
    first = extract_evidence({"results": [hit("one", ref="S9")]}, [])
    both = extract_evidence({"results": [hit("two", ref="S1")]}, first)
    assert [e["ref"] for e in both] == ["S1", "S2"]
    assert [e["ordinal"] for e in both] == [1, 2]


def test_duplicates_malformed_and_empty_items_are_ignored() -> None:
    same = hit("same")
    items = [same, dict(same), {"page_id": "not-a-uuid", "excerpt": "x"}, hit(""), "junk"]
    out = extract_evidence({"results": items}, [])
    assert [e["excerpt"] for e in out] == ["same"]
    assert extract_evidence(None, out) == out
    assert extract_evidence({"other": 1}, out) == out


def test_citations_key_is_recognised_and_evidence_is_capped() -> None:
    many = {"citations": [hit(f"text {i}") for i in range(MAX_EVIDENCE + 10)]}
    assert len(extract_evidence(many, [])) == MAX_EVIDENCE


def test_to_citations_returns_only_cited_labels_in_the_m3_shape() -> None:
    evidence = extract_evidence({"results": [hit("a"), hit("b")]}, [])
    out = to_citations(evidence, ["S2", "S7"])
    assert [c["ref"] for c in out] == ["S2"]
    assert {
        "ref",
        "page_id",
        "block_id",
        "source_block_id",
        "page_title",
        "heading_path",
        "excerpt",
        "route",
        "available",
    } <= out[0].keys()
