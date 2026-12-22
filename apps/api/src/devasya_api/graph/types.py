"""Typed values passed between extraction, resolution and storage (no I/O)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

NODE_TYPES: tuple[str, ...] = (
    "person",
    "organization",
    "project",
    "document",
    "page",
    "task",
    "decision",
    "event",
    "concept",
    "topic",
    "tool",
    "custom",
)
EDGE_TYPES: tuple[str, ...] = (
    "WORKS_ON",
    "CREATED",
    "OWNS",
    "BELONGS_TO",
    "DEPENDS_ON",
    "RELATED_TO",
    "MENTIONS",
    "DECIDED_IN",
    "SUPERSEDES",
    "CONTRADICTS",
    "DERIVED_FROM",
    "ASSIGNED_TO",
    "PARTICIPATED_IN",
)
Basis = Literal["structural", "extracted", "user"]
SNIPPET_CHARS = 300

# Entity key inside one page extraction: (type, custom_type or "", normalized name). Page
# nodes use ("page", "", "<page uuid>") and page references ("page_ref", "", "<page uuid>").
EntityKey = tuple[str, str, str]


def page_key(page_id: UUID) -> EntityKey:
    return ("page", "", str(page_id))


def snippet(text: str, start: int = 0, end: int | None = None) -> str:
    """At most ``SNIPPET_CHARS`` characters around ``[start, end)`` of ``text``."""
    end = len(text) if end is None else end
    if len(text) <= SNIPPET_CHARS:
        return text
    middle = (start + end) // 2
    lo = max(0, min(middle - SNIPPET_CHARS // 2, len(text) - SNIPPET_CHARS))
    return text[lo : lo + SNIPPET_CHARS]


@dataclass(frozen=True, slots=True)
class BlockInput:
    source_block_id: str
    block_type: str
    text: str
    heading_path: tuple[str, ...] = ()
    properties: dict[str, Any] = field(default_factory=dict)
    depth: int = 0


@dataclass(frozen=True, slots=True)
class PageInput:
    page_id: UUID
    title: str
    blocks: tuple[BlockInput, ...]
    parent_page_id: UUID | None = None
    # Other active pages of the workspace (id -> title) to resolve page references
    # ("superseded by ADR 014", "replaces the 2023 policy", links).
    page_titles: dict[UUID, str] = field(default_factory=dict)
    # Entities already known in the workspace (type, custom_type or "", name), for mention
    # linking across pages.
    known_entities: tuple[tuple[str, str, str], ...] = ()


@dataclass(slots=True)
class Evidence:
    source_block_id: str | None
    snippet: str
    confidence: float


@dataclass(slots=True)
class ExtractedEntity:
    key: EntityKey
    type: str
    name: str
    confidence: float
    custom_type: str | None = None
    summary: str = ""
    aliases: list[str] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)
    # Set for page nodes and entities that *are* a page (an event page, a referenced page).
    page_id: UUID | None = None
    evidence: list[Evidence] = field(default_factory=list)


@dataclass(slots=True)
class ExtractedRelation:
    source: EntityKey
    target: EntityKey
    type: str
    basis: Basis
    confidence: float
    evidence: list[Evidence] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PageExtraction:
    page_id: UUID
    method: str
    version: str
    entities: dict[EntityKey, ExtractedEntity] = field(default_factory=dict)
    relations: dict[tuple[EntityKey, EntityKey, str], ExtractedRelation] = field(
        default_factory=dict
    )
    flagged_blocks: list[str] = field(default_factory=list)
    flagged_categories: list[str] = field(default_factory=list)
    truncated: bool = False
