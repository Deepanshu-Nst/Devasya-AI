"""Evidence: citations extracted from what tools actually retrieved.

The final summary may cite only entries collected here. Labels (``S1``, ``S2`` ...) are
assigned by this module in retrieval order, never taken from model or tool text.
"""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import UUID

from devasya_api.domain.agents import AgentCitation

MAX_EVIDENCE = 30
_EXCERPT_CHARS = 500


def _as_uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _key(item: dict[str, Any]) -> str:
    raw = "|".join(
        str(item.get(k) or "") for k in ("page_id", "block_id", "source_block_id", "excerpt")
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def extract_evidence(
    output: dict[str, Any] | None, existing: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Return ``existing`` plus new citations found in a tool output.

    Recognised shapes: ``{"results": [...]}`` (search) and ``{"citations": [...]}``
    (summaries, citation lookups). Items without a valid page id are ignored.
    """
    if not output:
        return existing
    candidates: list[Any] = []
    for field in ("results", "citations"):
        value = output.get(field)
        if isinstance(value, list):
            candidates.extend(value)
    merged = list(existing)
    seen = {_key(e) for e in merged}
    for item in candidates:
        if len(merged) >= MAX_EVIDENCE:
            break
        if not isinstance(item, dict):
            continue
        page_id = _as_uuid(item.get("page_id"))
        if page_id is None:
            continue
        block_id = _as_uuid(item.get("block_id"))
        entry = {
            "page_id": str(page_id),
            "block_id": str(block_id) if block_id else None,
            "source_block_id": (
                str(item["source_block_id"])[:100] if item.get("source_block_id") else None
            ),
            "page_title": str(item.get("page_title") or "")[:200],
            "heading_path": [str(h)[:100] for h in (item.get("heading_path") or [])][:6],
            "excerpt": str(item.get("excerpt") or item.get("text") or "")[:_EXCERPT_CHARS],
            "route": str(item.get("route") or "")[:300],
            "source_revision": (
                item["source_revision"] if isinstance(item.get("source_revision"), int) else None
            ),
            "available": True,
        }
        if not entry["excerpt"]:
            continue
        key = _key(entry)
        if key in seen:
            continue
        seen.add(key)
        number = len(merged) + 1
        entry["ref"] = f"S{number}"
        entry["ordinal"] = number
        merged.append(entry)
    return merged


def to_citations(evidence: list[dict[str, Any]], cited: list[str]) -> list[dict[str, Any]]:
    """Serialisable ``AgentCitation`` dicts for the labels the summary actually cites."""
    out = []
    for entry in evidence:
        if entry["ref"] in cited:
            out.append(AgentCitation.model_validate(entry).model_dump(mode="json"))
    return out
