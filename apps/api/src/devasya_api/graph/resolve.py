"""Entity resolution: map an extracted entity to an existing node, a new node, or a new node
plus a merge candidate for a person to review.

Scoring (:func:`score_match`, pure) combines, for two names of the *same* type:

* exact normalized name (1.0) or a known alias (0.98) -- see ``graph.text.normalize_name``
  (case, punctuation, honorifics, possessives, organization legal suffixes);
* person rules: "M. Lindqvist" vs "Marta Lindqvist" (same surname, matching initial, 0.93);
  a lone first name or surname matching one part of a full name (0.8);
* containment for organizations, projects, tools and products ("Harborline" in
  "Harborline Freight", 0.8);
* pg_trgm trigram similarity of the normalized names and, when an embedder is configured,
  the cosine similarity of name embeddings (equal weights when both are known).

``score >= GRAPH_AUTO_MERGE_THRESHOLD`` links the entity to the existing node (its name is
added as an alias); ``GRAPH_CANDIDATE_THRESHOLD <= score <`` that creates a new node and a
``kg_merge_candidates`` row whose ``reasons`` explain the score; lower scores create a new
node. A partial unique index guarantees one active node per (workspace, type, normalized
name), so the resolver never creates a duplicate of an exact name.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.graph.text import normalize_name, tokens, trigram_similarity
from devasya_api.graph.types import ExtractedEntity
from devasya_api.knowledge.providers import AsyncEmbedder
from devasya_api.retrieval.service import vector_literal

logger = logging.getLogger("devasya_api.graph.resolve")

MAX_ALIASES = 32
FUZZY_TYPES = frozenset({"person", "organization", "project", "tool", "custom", "concept"})
EMBED_TYPES = FUZZY_TYPES
_CONTAINMENT_TYPES = frozenset({"organization", "project", "tool", "custom"})


@dataclass(frozen=True, slots=True)
class NodeCandidate:
    id: UUID
    name: str
    normalized_name: str
    aliases: tuple[str, ...] = ()
    alias_keys: tuple[str, ...] = ()
    trigram: float | None = None  # pg_trgm similarity from SQL (recomputed when absent)
    embedding: float | None = None  # cosine similarity of name embeddings


@dataclass(frozen=True, slots=True)
class MatchScore:
    score: float
    reasons: dict[str, Any] = field(default_factory=dict)


def _person_rule(a: list[str], b: list[str]) -> tuple[float, str] | None:
    if len(a) >= 2 and len(b) >= 2 and a[-1] == b[-1]:
        first_a, first_b = a[0], b[0]
        if first_a != first_b and (
            (len(first_a) == 1 and first_b.startswith(first_a))
            or (len(first_b) == 1 and first_a.startswith(first_b))
        ):
            return 0.93, "same surname and matching initial"
    if (len(a) == 1) != (len(b) == 1):
        single, full = (a, b) if len(a) == 1 else (b, a)
        if len(single[0]) >= 3 and single[0] in (full[0], full[-1]):
            return 0.8, "single name matches part of the full name"
    return None


def score_match(
    entity_type: str,
    name: str,
    candidate: NodeCandidate,
    *,
    normalized: str | None = None,
) -> MatchScore:
    """How likely ``name`` (of ``entity_type``) denotes ``candidate`` (same type assumed)."""
    norm = normalized if normalized is not None else normalize_name(name, entity_type)
    if not norm:
        return MatchScore(0.0, {"rule": "empty name"})
    if norm == candidate.normalized_name:
        return MatchScore(1.0, {"rule": "exact normalized name"})
    alias_keys = set(candidate.alias_keys) | {
        normalize_name(a, entity_type) for a in candidate.aliases
    }
    if norm in alias_keys:
        return MatchScore(0.98, {"rule": "known alias"})
    reasons: dict[str, Any] = {}
    best = 0.0
    a, b = tokens(norm), tokens(candidate.normalized_name)
    if entity_type == "person":
        rule = _person_rule(a, b)
        if rule is not None:
            best, reasons["rule"] = rule
    if entity_type in _CONTAINMENT_TYPES and a and b and a != b:
        short, long_ = (a, b) if len(a) < len(b) else (b, a)
        contained = len(short) < len(long_) and all(t in long_ for t in short)
        if contained and max(len(t) for t in short) >= 4 and best < 0.8:
            best, reasons["rule"] = 0.8, "one name contains the other"
    trigram = (
        candidate.trigram
        if candidate.trigram is not None
        else trigram_similarity(norm, candidate.normalized_name)
    )
    reasons["trigram"] = round(trigram, 3)
    combined = trigram
    if candidate.embedding is not None:
        reasons["embedding_cosine"] = round(candidate.embedding, 3)
        combined = 0.5 * trigram + 0.5 * candidate.embedding
    if combined > best:
        best = combined
        reasons["rule"] = (
            "trigram and name-embedding similarity"
            if candidate.embedding is not None
            else "trigram similarity"
        )
    return MatchScore(round(min(best, 0.99), 4), reasons)


def best_match(
    entity_type: str, name: str, candidates: Sequence[NodeCandidate]
) -> tuple[NodeCandidate, MatchScore] | None:
    norm = normalize_name(name, entity_type)
    scored = [(c, score_match(entity_type, name, c, normalized=norm)) for c in candidates]
    scored.sort(key=lambda item: (-item[1].score, str(item[0].id)))
    return scored[0] if scored else None


@dataclass(frozen=True, slots=True)
class Resolution:
    node_id: UUID
    created: bool
    linked_score: float | None = None
    candidate_of: UUID | None = None


_EXACT = text(
    """
    SELECT id, name, normalized_name, aliases, properties
    FROM kg_nodes
    WHERE workspace_id = :w AND type = :t AND coalesce(custom_type, '') = :ct
      AND status = 'active'
      AND (normalized_name = :n OR coalesce(properties->'alias_keys', '[]'::jsonb) ? :n)
    ORDER BY (normalized_name = :n) DESC, mention_count DESC, id
    LIMIT 1
    """
)
_FUZZY = text(
    """
    SELECT id, name, normalized_name, aliases, properties,
           similarity(normalized_name, :n) AS trigram
    FROM kg_nodes
    WHERE workspace_id = :w AND type = :t AND coalesce(custom_type, '') = :ct
      AND status = 'active'
      AND (normalized_name % :n OR normalized_name LIKE :surname OR normalized_name LIKE :first
           OR :n LIKE normalized_name || ' %' OR :n LIKE '% ' || normalized_name)
    ORDER BY similarity(normalized_name, :n) DESC, id
    LIMIT 8
    """
)
_NEAREST = text(
    """
    SELECT id, name, normalized_name, aliases, properties,
           similarity(normalized_name, :n) AS trigram,
           1 - (name_embedding <=> CAST(:vec AS vector)) AS cosine
    FROM kg_nodes
    WHERE workspace_id = :w AND type = :t AND coalesce(custom_type, '') = :ct
      AND status = 'active' AND name_embedding IS NOT NULL AND embedding_model_key = :mk
    ORDER BY name_embedding <=> CAST(:vec AS vector)
    LIMIT 5
    """
)
_INSERT = text(
    """
    INSERT INTO kg_nodes (workspace_id, type, custom_type, name, normalized_name, aliases,
        summary, properties, page_id, confidence, extraction_method, model_version,
        name_embedding, embedding_model_key)
    VALUES (:w, :t, :ct, :name, :n, :aliases, :summary, CAST(:props AS jsonb), :page_id,
        :confidence, :method, :version, CAST(:vec AS vector), :mk)
    ON CONFLICT (workspace_id, type, normalized_name) WHERE status = 'active' DO NOTHING
    RETURNING id
    """
)
_ADD_ALIAS = text(
    """
    UPDATE kg_nodes SET
        aliases = CASE WHEN cardinality(aliases) < :max AND NOT (:alias = ANY(aliases))
                       THEN array_append(aliases, :alias) ELSE aliases END,
        properties = jsonb_set(properties, '{alias_keys}',
            (SELECT coalesce(jsonb_agg(DISTINCT k), '[]'::jsonb) FROM (
                SELECT jsonb_array_elements_text(
                    coalesce(properties->'alias_keys', '[]'::jsonb)) AS k
                UNION SELECT :alias_key) keys))
    WHERE id = :id AND workspace_id = :w
    """
)
_CANDIDATE = text(
    """
    INSERT INTO kg_merge_candidates (workspace_id, node_id, duplicate_node_id, score, reasons)
    VALUES (:w, :keep, :dup, :score, CAST(:reasons AS jsonb))
    ON CONFLICT (workspace_id, node_id, duplicate_node_id) DO NOTHING
    """
)


def _candidate(row: Any, *, cosine: float | None = None) -> NodeCandidate:
    props = row.properties if isinstance(row.properties, dict) else {}
    raw_keys = props.get("alias_keys")
    keys: list[Any] = raw_keys if isinstance(raw_keys, list) else []
    return NodeCandidate(
        id=row.id,
        name=row.name,
        normalized_name=row.normalized_name,
        aliases=tuple(row.aliases or ()),
        alias_keys=tuple(str(k) for k in keys),
        trigram=float(row.trigram) if getattr(row, "trigram", None) is not None else None,
        embedding=cosine,
    )


class Resolver:
    """Resolves extracted entities to ``kg_nodes`` rows (worker session, one workspace)."""

    def __init__(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        *,
        auto_threshold: float,
        candidate_threshold: float,
        method: str,
        version: str,
        embedder: AsyncEmbedder | None = None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.auto = auto_threshold
        self.candidate = min(candidate_threshold, auto_threshold)
        self.method = method
        self.version = version
        self.embedder = embedder
        self._vectors: dict[str, list[float]] = {}

    async def prepare(self, entities: Sequence[ExtractedEntity]) -> None:
        """Embed the names of fuzzy-resolvable entities in one batch (when configured)."""
        if self.embedder is None:
            return
        names = sorted({e.name for e in entities if e.type in EMBED_TYPES} - set(self._vectors))
        if not names:
            return
        try:
            vectors = await self.embedder.embed_documents(names)
        except Exception as exc:  # noqa: BLE001 - name embeddings are optional
            logger.warning("name embedding failed", extra={"error_class": type(exc).__name__})
            return
        self._vectors.update(zip(names, vectors, strict=True))

    async def resolve(self, entity: ExtractedEntity) -> Resolution:
        etype, ctype = entity.type, entity.custom_type or ""
        norm = normalize_name(entity.name, etype)
        params = {"w": self.workspace_id, "t": etype, "ct": ctype, "n": norm}
        row = (await self.session.execute(_EXACT, params)).first()
        if row is not None:
            if row.normalized_name != norm or row.name != entity.name:
                await self._alias(row.id, entity.name, norm)
            return Resolution(row.id, False, 1.0)
        match: tuple[NodeCandidate, MatchScore] | None = None
        if etype in FUZZY_TYPES:
            match = await self._best(entity, norm)
        if match is not None and match[1].score >= self.auto:
            await self._alias(match[0].id, entity.name, norm)
            return Resolution(match[0].id, False, match[1].score)
        node_id = await self._insert(entity, norm)
        if match is not None and match[1].score >= self.candidate and match[0].id != node_id:
            reasons = {
                **match[1].reasons,
                "score": match[1].score,
                "auto_merge_threshold": self.auto,
                "explanation": (
                    f"Possible duplicate of an existing {etype} ({match[1].reasons.get('rule')}); "
                    "below the automatic merge threshold, so a person decides."
                ),
            }
            await self.session.execute(
                _CANDIDATE,
                {
                    "w": self.workspace_id,
                    "keep": match[0].id,
                    "dup": node_id,
                    "score": match[1].score,
                    "reasons": json.dumps(reasons),
                },
            )
            return Resolution(node_id, True, match[1].score, candidate_of=match[0].id)
        return Resolution(node_id, True)

    async def _best(
        self, entity: ExtractedEntity, norm: str
    ) -> tuple[NodeCandidate, MatchScore] | None:
        parts = norm.split(" ")
        params = {
            "w": self.workspace_id,
            "t": entity.type,
            "ct": entity.custom_type or "",
            "n": norm,
            "surname": f"% {parts[-1]}" if len(parts) > 1 or len(norm) >= 3 else "",
            "first": f"{parts[0]} %" if len(parts[0]) >= 3 else "",
        }
        candidates = {r.id: _candidate(r) for r in await self.session.execute(_FUZZY, params)}
        vector = self._vectors.get(entity.name)
        if vector is not None and self.embedder is not None:
            rows = await self.session.execute(
                _NEAREST,
                {**params, "vec": vector_literal(vector), "mk": self.embedder.model_key},
            )
            for r in rows:
                candidates[r.id] = _candidate(r, cosine=float(r.cosine))
        return best_match(entity.type, entity.name, list(candidates.values()))

    async def _insert(self, entity: ExtractedEntity, norm: str) -> UUID:
        vector = self._vectors.get(entity.name)
        props = dict(entity.properties)
        props["alias_keys"] = []
        for attempt_norm in (norm, f"{norm} {entity.custom_type}" if entity.custom_type else None):
            if attempt_norm is None:
                break
            new_id = (
                await self.session.execute(
                    _INSERT,
                    {
                        "w": self.workspace_id,
                        "t": entity.type,
                        "ct": entity.custom_type,
                        "name": entity.name[:200],
                        "n": attempt_norm[:200],
                        "aliases": [],
                        "summary": entity.summary[:1000],
                        "props": json.dumps(props, default=str)[:8000],
                        "page_id": entity.page_id,
                        "confidence": max(0.0, min(1.0, entity.confidence)),
                        "method": self.method,
                        "version": self.version,
                        "vec": vector_literal(vector) if vector is not None else None,
                        "mk": self.embedder.model_key
                        if vector is not None and self.embedder
                        else None,
                    },
                )
            ).scalar_one_or_none()
            if new_id is not None:
                return UUID(str(new_id))
            # Concurrent insert of the same name (or a custom node of another custom type).
            row = (
                await self.session.execute(
                    _EXACT,
                    {
                        "w": self.workspace_id,
                        "t": entity.type,
                        "ct": entity.custom_type or "",
                        "n": attempt_norm[:200],
                    },
                )
            ).first()
            if row is not None:
                return UUID(str(row.id))
        raise RuntimeError("could not insert or find the node")

    async def _alias(self, node_id: UUID, name: str, norm: str) -> None:
        await self.session.execute(
            _ADD_ALIAS,
            {
                "id": node_id,
                "w": self.workspace_id,
                "alias": name[:200],
                "alias_key": norm,
                "max": MAX_ALIASES,
            },
        )
