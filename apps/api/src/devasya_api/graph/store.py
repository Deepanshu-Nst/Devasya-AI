"""Graph storage: incremental per-page updates, retirement, merges, rebuild and export.

Everything here runs as ``devasya_worker`` (column-level privileges, RLS ``worker_all``
policies) inside the caller's transaction. One page update:

1. Lock ``kg_page_state`` (insert if missing). Skip when ``extracted_version`` equals the
   page version (``GREATEST(page_documents.version, page_index_status.projected_revision)``)
   unless forced (rebuild, title change, restore).
2. Archived or missing page: delete the page's evidence, recompute, retire (see 6).
3. Read the projected blocks, screen them (``safety.screen``), extract (heuristic, plus LLM
   relations when ``GRAPH_EXTRACTOR=llm``), classify the content type when the classifier
   adapter is configured.
4. Replace the page's evidence: delete ``kg_evidence`` rows of the page, resolve entities
   (``graph.resolve``), upsert edges, insert evidence (snippet <= 300 chars, block id,
   method, version, page version).
5. Recompute every node and edge whose evidence changed: weight = evidence count,
   confidence = noisy-or of evidence confidences (capped at 0.99), basis/status from the
   evidence: any ``structural`` evidence -> ``structural``/``confirmed``; otherwise
   ``extracted``/``inferred``. A person's decision is kept: rejected stays rejected, a
   user-confirmed edge becomes ``basis = 'user'`` and is never retired.
6. Retire what has no evidence left: edges -> ``deleted`` (unless user-kept or rejected),
   nodes -> ``deleted`` (page nodes when their page is archived or gone), and edges that
   touch a retired node.

Logs carry ids and counts only, never block text or names.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.config import Settings
from devasya_api.graph.extract import (
    EXTRACTOR_METHOD,
    EXTRACTOR_VERSION,
    LLM_METHOD,
    add_llm_relations,
    extract_page,
)
from devasya_api.graph.resolve import Resolver
from devasya_api.graph.text import clean_display, normalize_name
from devasya_api.graph.types import BlockInput, EntityKey, PageExtraction, PageInput
from devasya_api.knowledge.providers import AsyncEmbedder
from devasya_api.safety.injection import DETECTOR as SCREEN_DETECTOR

logger = logging.getLogger("devasya_api.graph.store")

STRUCTURAL_METHOD = "structural"
MAX_PAGE_TITLES = 5000
MAX_KNOWN_ENTITIES = 2000
MAX_PAGE_BLOCKS = 2000
CLASSIFIER_INPUT_CHARS = 4000
_UUID_ARRAY = ARRAY(PG_UUID(as_uuid=True))


# ------------------------------------------------------------------ capabilities
@dataclass(frozen=True, slots=True)
class Capabilities:
    """Optional column privileges of the worker role (see knowledge-graph.md, "Limits").

    Without ``pages.parent_page_id`` the child -> parent ``BELONGS_TO`` edges are skipped;
    without ``blocks.properties`` explicit page links are skipped; without ``blocks.depth``
    nested list items are treated like top-level items.
    """

    parent_page: bool = False
    block_properties: bool = False
    block_depth: bool = False


_CAPS = text(
    "SELECT has_column_privilege('pages', 'parent_page_id', 'SELECT') AS parent_page, "
    "has_column_privilege('blocks', 'properties', 'SELECT') AS block_properties, "
    "has_column_privilege('blocks', 'depth', 'SELECT') AS block_depth"
)
_caps_cache: dict[str, Capabilities] = {}


async def capabilities(session: AsyncSession) -> Capabilities:
    bind = session.get_bind()
    key = str(getattr(bind, "url", "default"))
    if key not in _caps_cache:
        row = (await session.execute(_CAPS)).one()
        _caps_cache[key] = Capabilities(
            bool(row.parent_page), bool(row.block_properties), bool(row.block_depth)
        )
    return _caps_cache[key]


# ------------------------------------------------------------------ SQL
_PAGE = text(
    """
    SELECT p.title, p.archived_at IS NOT NULL AS archived,
           GREATEST(COALESCE(pd.version, 0), COALESCE(pis.projected_revision, 0)) AS version
    FROM pages p
    LEFT JOIN page_documents pd ON pd.page_id = p.id AND pd.workspace_id = p.workspace_id
    LEFT JOIN page_index_status pis ON pis.page_id = p.id AND pis.workspace_id = p.workspace_id
    WHERE p.id = :p AND p.workspace_id = :w
    """
)
_PARENT = text("SELECT parent_page_id FROM pages WHERE id = :p AND workspace_id = :w")
_TITLES = text(
    "SELECT id, title FROM pages WHERE workspace_id = :w AND archived_at IS NULL "
    "ORDER BY id LIMIT :limit"
)
_KNOWN = text(
    """
    SELECT type, coalesce(custom_type, '') AS custom_type, name FROM kg_nodes
    WHERE workspace_id = :w AND status = 'active'
      AND type IN ('person', 'organization', 'project', 'tool', 'custom', 'concept')
    ORDER BY mention_count DESC, id LIMIT :limit
    """
)
_ENSURE_STATE = text(
    "INSERT INTO kg_page_state (page_id, workspace_id) VALUES (:p, :w) "
    "ON CONFLICT (page_id) DO NOTHING"
)
_LOCK_STATE = text(
    "SELECT extracted_version, status FROM kg_page_state "
    "WHERE page_id = :p AND workspace_id = :w FOR UPDATE"
)
_SET_STATE = text(
    """
    UPDATE kg_page_state SET status = :status, extracted_version = :version,
        extractor_version = :extractor, entity_count = :entities, edge_count = :edges,
        error_code = :error,
        content_type = COALESCE(:content_type, content_type),
        content_type_confidence = COALESCE(:ct_confidence, content_type_confidence),
        classifier_version = COALESCE(:classifier_version, classifier_version)
    WHERE page_id = :p AND workspace_id = :w
    """
)
_OLD_EVIDENCE = text(
    "SELECT node_id, edge_id FROM kg_evidence WHERE workspace_id = :w AND page_id = ANY(:pages)"
).bindparams(bindparam("pages", type_=_UUID_ARRAY))
_DELETE_EVIDENCE = text(
    "DELETE FROM kg_evidence WHERE workspace_id = :w AND page_id = ANY(:pages)"
).bindparams(bindparam("pages", type_=_UUID_ARRAY))
_PAGE_NODE = text(
    """
    SELECT id, name FROM kg_nodes
    WHERE workspace_id = :w AND type = 'page' AND page_id = :p AND status = 'active'
    ORDER BY created_at LIMIT 1
    """
)
_INSERT_PAGE_NODE = text(
    """
    INSERT INTO kg_nodes (workspace_id, type, name, normalized_name, page_id, confidence,
        extraction_method, model_version)
    VALUES (:w, 'page', :name, :n, :p, 1.0, 'structural', :version)
    ON CONFLICT (workspace_id, type, normalized_name) WHERE status = 'active' DO NOTHING
    RETURNING id
    """
)
_RENAME_PAGE_NODE = text(
    "UPDATE kg_nodes SET name = :name, normalized_name = :n WHERE id = :id AND workspace_id = :w"
)
_INSERT_EVIDENCE = text(
    """
    INSERT INTO kg_evidence (workspace_id, node_id, edge_id, page_id, source_block_id, snippet,
        extraction_method, model_version, confidence, page_version)
    VALUES (:w, :node_id, :edge_id, :p, :block, :snippet, :method, :version, :confidence,
        :page_version)
    """
)
_UPSERT_EDGE = text(
    """
    INSERT INTO kg_edges (workspace_id, source_node_id, target_node_id, type, status, basis,
        confidence, weight, properties, extraction_method, model_version)
    VALUES (:w, :s, :t, :type, :status, :basis, :confidence, 1, CAST(:props AS jsonb),
        :method, :version)
    ON CONFLICT (workspace_id, source_node_id, target_node_id, type) DO UPDATE
        SET extraction_method = EXCLUDED.extraction_method,
            model_version = EXCLUDED.model_version
    RETURNING id
    """
)
_RECOMPUTE_EDGES = text(
    """
    WITH ids AS (SELECT DISTINCT unnest(CAST(:ids AS uuid[])) AS id),
    ev AS (
        SELECT edge_id, count(*) AS n,
               1 - exp(sum(ln(1 - least(confidence, 0.99)))) AS conf,
               bool_or(extraction_method = 'structural') AS structural
        FROM kg_evidence WHERE workspace_id = :w AND edge_id IN (SELECT id FROM ids)
        GROUP BY edge_id
    ),
    s AS (SELECT ids.id, ev.n, ev.conf, ev.structural FROM ids LEFT JOIN ev ON ev.edge_id = ids.id)
    UPDATE kg_edges e SET
        weight = coalesce(s.n, 0),
        confidence = CASE WHEN s.n IS NULL THEN e.confidence ELSE least(0.99, s.conf) END,
        basis = CASE
            WHEN e.basis = 'user' OR (e.decided_by IS NOT NULL AND e.status = 'confirmed')
                THEN 'user'
            WHEN s.structural THEN 'structural'
            WHEN s.n IS NULL THEN e.basis
            ELSE 'extracted' END,
        status = CASE
            WHEN e.status = 'rejected' THEN 'rejected'
            WHEN e.basis = 'user' OR (e.decided_by IS NOT NULL AND e.status = 'confirmed')
                THEN 'confirmed'
            WHEN s.n IS NULL THEN 'deleted'
            WHEN s.structural THEN 'confirmed'
            WHEN e.decided_by IS NOT NULL AND e.status <> 'deleted' THEN e.status
            ELSE 'inferred' END
    FROM s
    WHERE e.id = s.id AND e.workspace_id = :w
    """
)
_EDGE_DELETED_AT = text(
    """
    UPDATE kg_edges SET deleted_at = CASE WHEN status = 'deleted' THEN coalesce(deleted_at, now())
                                          ELSE NULL END
    WHERE workspace_id = :w AND id = ANY(:ids)
      AND ((status = 'deleted') <> (deleted_at IS NOT NULL))
    """
).bindparams(bindparam("ids", type_=_UUID_ARRAY))
_RECOMPUTE_NODES = text(
    """
    WITH ids AS (SELECT DISTINCT unnest(CAST(:ids AS uuid[])) AS id),
    ev AS (
        SELECT node_id, count(*) AS n, 1 - exp(sum(ln(1 - least(confidence, 0.99)))) AS conf
        FROM kg_evidence WHERE workspace_id = :w AND node_id IN (SELECT id FROM ids)
        GROUP BY node_id
    ),
    s AS (SELECT ids.id, ev.n, ev.conf FROM ids LEFT JOIN ev ON ev.node_id = ids.id)
    UPDATE kg_nodes n SET
        mention_count = coalesce(s.n, 0),
        confidence = CASE WHEN s.n IS NULL THEN n.confidence ELSE least(0.99, s.conf) END,
        status = CASE
            WHEN n.status <> 'active' THEN n.status
            WHEN n.type = 'page' THEN CASE
                WHEN n.page_id IS NULL OR EXISTS (
                    SELECT 1 FROM pages p WHERE p.id = n.page_id AND p.workspace_id = n.workspace_id
                      AND p.archived_at IS NOT NULL) THEN 'deleted'
                ELSE 'active' END
            WHEN s.n IS NULL AND NOT EXISTS (
                SELECT 1 FROM kg_edges e WHERE e.workspace_id = n.workspace_id
                  AND (e.source_node_id = n.id OR e.target_node_id = n.id)
                  AND e.basis = 'user' AND e.status = 'confirmed') THEN 'deleted'
            ELSE 'active' END,
        deleted_at = CASE
            WHEN n.status <> 'active' THEN n.deleted_at
            WHEN n.type = 'page' AND (n.page_id IS NULL OR EXISTS (
                    SELECT 1 FROM pages p WHERE p.id = n.page_id AND p.workspace_id = n.workspace_id
                      AND p.archived_at IS NOT NULL)) THEN now()
            WHEN n.type <> 'page' AND s.n IS NULL AND NOT EXISTS (
                SELECT 1 FROM kg_edges e WHERE e.workspace_id = n.workspace_id
                  AND (e.source_node_id = n.id OR e.target_node_id = n.id)
                  AND e.basis = 'user' AND e.status = 'confirmed') THEN now()
            ELSE NULL END
    FROM s
    WHERE n.id = s.id AND n.workspace_id = :w
    RETURNING n.id, n.status
    """
)
_RETIRE_INCIDENT = text(
    """
    UPDATE kg_edges SET status = 'deleted', deleted_at = now()
    WHERE workspace_id = :w AND status IN ('inferred', 'confirmed') AND basis <> 'user'
      AND (source_node_id = ANY(:ids) OR target_node_id = ANY(:ids))
    RETURNING id
    """
).bindparams(bindparam("ids", type_=_UUID_ARRAY))
_SECURITY_EVENT = text(
    """
    INSERT INTO security_events (workspace_id, category, source, severity, detector, details)
    VALUES (:w, 'prompt_injection', 'graph', :severity, :detector, CAST(:details AS jsonb))
    """
)


@dataclass(slots=True)
class GraphOutcome:
    """Counts only. ``name`` is a short label (never page data)."""

    name: str
    entities: int = 0
    edges: int = 0
    evidence: int = 0
    retired_nodes: int = 0
    retired_edges: int = 0
    flagged_blocks: int = 0
    llm_relations: int = 0
    truncated: bool = False
    content_type: str | None = None
    ms: float = 0.0


@dataclass(slots=True)
class GraphDeps:
    """Optional collaborators of a page update (all may be ``None``)."""

    embedder: AsyncEmbedder | None = None
    llm: Any | None = None
    classifier: Any | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def extractor_version(settings: Settings, llm: Any | None) -> tuple[str, str]:
    if settings.graph_extractor == "llm" and llm is not None:
        return LLM_METHOD, f"{EXTRACTOR_VERSION}+llm:{settings.llm_model or 'unknown'}"[:200]
    return EXTRACTOR_METHOD, EXTRACTOR_VERSION


# ------------------------------------------------------------------ page update
async def update_page_graph(
    session: AsyncSession,
    settings: Settings,
    *,
    workspace_id: UUID,
    page_id: UUID,
    force: bool = False,
    deps: GraphDeps | None = None,
) -> GraphOutcome:
    """Bring the graph in line with the page's current projection (see module docstring)."""
    started = time.perf_counter()
    deps = deps or GraphDeps()
    key = {"p": page_id, "w": workspace_id}
    page = (await session.execute(_PAGE, key)).first()
    if page is None:
        return GraphOutcome("page_missing")
    await session.execute(_ENSURE_STATE, key)
    state = (await session.execute(_LOCK_STATE, key)).one()
    version = int(page.version)
    if page.archived:
        outcome = await remove_pages(session, workspace_id, [page_id])
        outcome.ms = round((time.perf_counter() - started) * 1000, 1)
        return outcome
    if (
        not force
        and state.status == "extracted"
        and state.extracted_version is not None
        and int(state.extracted_version) == version
    ):
        return GraphOutcome("already_current")

    caps = await capabilities(session)
    parent_id = None
    if caps.parent_page:
        parent_id = (await session.execute(_PARENT, key)).scalar_one_or_none()
    blocks = await _blocks(session, workspace_id, page_id, caps)
    titles = {
        r.id: r.title
        for r in await session.execute(_TITLES, {"w": workspace_id, "limit": MAX_PAGE_TITLES})
    }
    known = tuple(
        (r.type, r.custom_type, r.name)
        for r in await session.execute(_KNOWN, {"w": workspace_id, "limit": MAX_KNOWN_ENTITIES})
    )
    page_input = PageInput(
        page_id=page_id,
        title=page.title or "",
        blocks=tuple(blocks),
        parent_page_id=parent_id if parent_id in titles else None,
        page_titles=titles,
        known_entities=known,
    )
    extraction = extract_page(page_input, max_entities=settings.graph_max_entities_per_page)
    method, model_version = extractor_version(settings, deps.llm)
    llm_added = 0
    if method == LLM_METHOD and deps.llm is not None:
        try:
            llm_added = await add_llm_relations(
                extraction, blocks, deps.llm, settings.llm_model or ""
            )
        except Exception as exc:  # noqa: BLE001 - heuristic result stands
            logger.warning(
                "llm relation extraction failed", extra={"error_class": type(exc).__name__}
            )
    content = await _classify(deps.classifier, blocks)

    outcome = await apply_extraction(
        session,
        settings,
        workspace_id=workspace_id,
        extraction=extraction,
        page_version=version,
        method=method,
        model_version=model_version,
        embedder=deps.embedder,
    )
    outcome.llm_relations = llm_added
    outcome.content_type = content[0] if content else None
    if extraction.flagged_blocks and (
        state.extracted_version is None or int(state.extracted_version) != version or force
    ):
        await _record_injection(session, workspace_id, page_id, extraction)
    await session.execute(
        _SET_STATE,
        {
            **key,
            "status": "extracted",
            "version": version,
            "extractor": model_version,
            "entities": outcome.entities,
            "edges": outcome.edges,
            "error": None,
            "content_type": content[0] if content else None,
            "ct_confidence": content[1] if content else None,
            "classifier_version": content[2] if content else None,
        },
    )
    outcome.ms = round((time.perf_counter() - started) * 1000, 1)
    logger.info(
        "graph page updated",
        extra={
            "workspace_id": str(workspace_id),
            "page_id": str(page_id),
            "entities": outcome.entities,
            "edges": outcome.edges,
            "retired_nodes": outcome.retired_nodes,
            "retired_edges": outcome.retired_edges,
            "flagged_blocks": outcome.flagged_blocks,
            "graph_ms": outcome.ms,
        },
    )
    return outcome


async def _blocks(
    session: AsyncSession, workspace_id: UUID, page_id: UUID, caps: Capabilities
) -> list[BlockInput]:
    columns = "source_block_id, block_type, text, heading_path"
    if caps.block_properties:
        columns += ", properties"
    if caps.block_depth:
        columns += ", depth"
    statement = text(
        f"SELECT {columns} FROM blocks WHERE page_id = :p AND workspace_id = :w "  # noqa: S608
        "ORDER BY ordinal, id LIMIT :limit"
    )
    rows = await session.execute(
        statement, {"p": page_id, "w": workspace_id, "limit": MAX_PAGE_BLOCKS}
    )
    out: list[BlockInput] = []
    for row in rows:
        if not row.source_block_id:
            continue  # rows from before the M3 projection have no stable block id
        props = getattr(row, "properties", None)
        out.append(
            BlockInput(
                source_block_id=str(row.source_block_id)[:128],
                block_type=row.block_type,
                text=row.text or "",
                heading_path=tuple(row.heading_path or ()),
                properties=props if isinstance(props, dict) else {},
                depth=int(getattr(row, "depth", 0) or 0),
            )
        )
    return out


async def _classify(
    classifier: Any | None, blocks: Sequence[BlockInput]
) -> tuple[str, float, str] | None:
    if classifier is None:
        return None
    body = "\n".join(b.text for b in blocks if b.text)[:CLASSIFIER_INPUT_CHARS]
    if not body.strip():
        return None
    try:
        [prediction] = await classifier.classify([body])
        label = str(prediction.label)
        return (
            label,
            float(prediction.confidence),
            str(getattr(classifier, "version", "unknown"))[:200],
        )
    except Exception as exc:  # noqa: BLE001 - classification is optional
        logger.warning("content classification failed", extra={"error_class": type(exc).__name__})
        return None


async def _record_injection(
    session: AsyncSession, workspace_id: UUID, page_id: UUID, extraction: PageExtraction
) -> None:
    details = {
        "page_id": str(page_id),
        "flagged_blocks": len(extraction.flagged_blocks),
        "categories": extraction.flagged_categories[:10],
        "action": "excluded_from_graph",
    }
    await session.execute(
        _SECURITY_EVENT,
        {
            "w": workspace_id,
            "severity": "medium",
            "detector": SCREEN_DETECTOR,
            "details": json.dumps(details),
        },
    )


async def ensure_page_node(
    session: AsyncSession, workspace_id: UUID, page_id: UUID, title: str
) -> UUID:
    name = clean_display(title, 200) or "Untitled"
    norm = f"{normalize_name(name)[:150]} ~{page_id}".strip()
    row = (await session.execute(_PAGE_NODE, {"w": workspace_id, "p": page_id})).first()
    if row is not None:
        if row.name != name:
            await session.execute(
                _RENAME_PAGE_NODE, {"id": row.id, "w": workspace_id, "name": name, "n": norm}
            )
        return UUID(str(row.id))
    new_id = (
        await session.execute(
            _INSERT_PAGE_NODE,
            {
                "w": workspace_id,
                "p": page_id,
                "name": name,
                "n": norm,
                "version": EXTRACTOR_VERSION,
            },
        )
    ).scalar_one_or_none()
    if new_id is None:  # same normalized name already active (concurrent insert)
        found = (await session.execute(_PAGE_NODE, {"w": workspace_id, "p": page_id})).first()
        if found is None:
            raise RuntimeError("page node conflict")
        return UUID(str(found.id))
    return UUID(str(new_id))


async def apply_extraction(
    session: AsyncSession,
    settings: Settings,
    *,
    workspace_id: UUID,
    extraction: PageExtraction,
    page_version: int,
    method: str,
    model_version: str,
    embedder: AsyncEmbedder | None = None,
) -> GraphOutcome:
    """Replace the page's evidence with ``extraction`` and recompute what it touched."""
    page_id = extraction.page_id
    old_nodes, old_edges = set(), set()
    for row in await session.execute(_OLD_EVIDENCE, {"w": workspace_id, "pages": [page_id]}):
        if row.node_id:
            old_nodes.add(row.node_id)
        if row.edge_id:
            old_edges.add(row.edge_id)
    await session.execute(_DELETE_EVIDENCE, {"w": workspace_id, "pages": [page_id]})

    resolver = Resolver(
        session,
        workspace_id,
        auto_threshold=settings.graph_auto_merge_threshold,
        candidate_threshold=settings.graph_candidate_threshold,
        method=method,
        version=model_version,
        embedder=embedder,
    )
    regular = [e for k, e in extraction.entities.items() if k[0] not in ("page", "page_ref")]
    await resolver.prepare(regular)
    ids: dict[EntityKey, UUID] = {}
    evidence_rows: list[dict[str, Any]] = []
    for key, entity in extraction.entities.items():
        if key[0] in ("page", "page_ref"):
            assert entity.page_id is not None  # noqa: S101 - set by the extractor
            ids[key] = await ensure_page_node(session, workspace_id, entity.page_id, entity.name)
            if key[0] == "page":
                evidence_rows.append(
                    _evidence_row(
                        workspace_id,
                        page_id,
                        page_version,
                        STRUCTURAL_METHOD,
                        model_version,
                        None,
                        "",
                        1.0,
                        node_id=ids[key],
                    )
                )
            continue
        resolution = await resolver.resolve(entity)
        ids[key] = resolution.node_id
        for item in entity.evidence:
            evidence_rows.append(
                _evidence_row(
                    workspace_id,
                    page_id,
                    page_version,
                    method,
                    model_version,
                    item.source_block_id,
                    item.snippet,
                    item.confidence,
                    node_id=resolution.node_id,
                )
            )
    edge_ids: set[UUID] = set()
    for relation in extraction.relations.values():
        source, target = ids.get(relation.source), ids.get(relation.target)
        if source is None or target is None or source == target:
            continue
        structural = relation.basis == "structural"
        rel_method = (
            STRUCTURAL_METHOD
            if structural
            else str(relation.properties.get("extraction_method", method))
        )
        edge_id = (
            await session.execute(
                _UPSERT_EDGE,
                {
                    "w": workspace_id,
                    "s": source,
                    "t": target,
                    "type": relation.type,
                    "status": "confirmed" if structural else "inferred",
                    "basis": "structural" if structural else "extracted",
                    "confidence": max(0.0, min(1.0, relation.confidence)),
                    "props": json.dumps({}),
                    "method": rel_method,
                    "version": model_version,
                },
            )
        ).scalar_one()
        edge_uuid = UUID(str(edge_id))
        edge_ids.add(edge_uuid)
        items = relation.evidence or []
        for item in items:
            evidence_rows.append(
                _evidence_row(
                    workspace_id,
                    page_id,
                    page_version,
                    rel_method,
                    model_version,
                    item.source_block_id,
                    item.snippet,
                    item.confidence,
                    edge_id=edge_uuid,
                )
            )
    if evidence_rows:
        await session.execute(_INSERT_EVIDENCE, evidence_rows)
    node_ids = set(ids.values())
    retired_nodes, retired_edges = await recompute(
        session, workspace_id, node_ids | old_nodes, edge_ids | old_edges
    )
    return GraphOutcome(
        "extracted",
        entities=len(node_ids),
        edges=len(edge_ids),
        evidence=len(evidence_rows),
        retired_nodes=retired_nodes,
        retired_edges=retired_edges,
        flagged_blocks=len(extraction.flagged_blocks),
        truncated=extraction.truncated,
    )


def _evidence_row(
    workspace_id: UUID,
    page_id: UUID,
    page_version: int,
    method: str,
    version: str,
    block: str | None,
    snippet_text: str,
    confidence: float,
    *,
    node_id: UUID | None = None,
    edge_id: UUID | None = None,
) -> dict[str, Any]:
    return {
        "w": workspace_id,
        "node_id": node_id,
        "edge_id": edge_id,
        "p": page_id,
        "block": block[:128] if block else None,
        "snippet": snippet_text[:300],
        "method": method,
        "version": version,
        "confidence": max(0.0, min(1.0, confidence)),
        "page_version": page_version,
    }


async def recompute(
    session: AsyncSession, workspace_id: UUID, node_ids: Iterable[UUID], edge_ids: Iterable[UUID]
) -> tuple[int, int]:
    """Recompute weights/confidence/status from evidence; retire what has none (module doc)."""
    nodes, edges = sorted(set(node_ids), key=str), sorted(set(edge_ids), key=str)
    retired_edges = 0
    if edges:
        await session.execute(_RECOMPUTE_EDGES, {"w": workspace_id, "ids": edges})
        await session.execute(_EDGE_DELETED_AT, {"w": workspace_id, "ids": edges})
    retired: list[UUID] = []
    if nodes:
        rows = await session.execute(_RECOMPUTE_NODES, {"w": workspace_id, "ids": nodes})
        retired = [UUID(str(r.id)) for r in rows if r.status == "deleted"]
    if retired:
        retired_edges += len(
            (await session.execute(_RETIRE_INCIDENT, {"w": workspace_id, "ids": retired})).all()
        )
    if edges:
        retired_edges += int(
            (
                await session.execute(
                    text(
                        "SELECT count(*) FROM kg_edges WHERE workspace_id = :w "
                        "AND id = ANY(:ids) AND status = 'deleted'"
                    ).bindparams(bindparam("ids", type_=_UUID_ARRAY)),
                    {"w": workspace_id, "ids": edges},
                )
            ).scalar_one()
        )
    return len(retired), retired_edges


async def remove_pages(
    session: AsyncSession, workspace_id: UUID, page_ids: Sequence[UUID]
) -> GraphOutcome:
    """Archived pages: their evidence is removed and what depended on it is retired."""
    pages = list(dict.fromkeys(page_ids))
    if not pages:
        return GraphOutcome("nothing_to_remove")
    nodes, edges = set(), set()
    for row in await session.execute(_OLD_EVIDENCE, {"w": workspace_id, "pages": pages}):
        if row.node_id:
            nodes.add(row.node_id)
        if row.edge_id:
            edges.add(row.edge_id)
    page_nodes = text(
        "SELECT id FROM kg_nodes WHERE workspace_id = :w AND type = 'page' AND status = 'active' "
        "AND page_id = ANY(:pages)"
    ).bindparams(bindparam("pages", type_=_UUID_ARRAY))
    nodes |= {r.id for r in await session.execute(page_nodes, {"w": workspace_id, "pages": pages})}
    await session.execute(_DELETE_EVIDENCE, {"w": workspace_id, "pages": pages})
    retired_nodes, retired_edges = await recompute(session, workspace_id, nodes, edges)
    await session.execute(
        text(
            "UPDATE kg_page_state SET status = 'skipped', extracted_version = NULL, "
            "entity_count = 0, edge_count = 0 WHERE workspace_id = :w AND page_id = ANY(:pages)"
        ).bindparams(bindparam("pages", type_=_UUID_ARRAY)),
        {"w": workspace_id, "pages": pages},
    )
    return GraphOutcome(
        "archived_removed", retired_nodes=retired_nodes, retired_edges=retired_edges
    )


async def mark_failed(
    session: AsyncSession, workspace_id: UUID, page_id: UUID, error_code: str
) -> None:
    await session.execute(_ENSURE_STATE, {"p": page_id, "w": workspace_id})
    await session.execute(
        text(
            "UPDATE kg_page_state SET status = 'failed', error_code = :code "
            "WHERE page_id = :p AND workspace_id = :w"
        ),
        {"p": page_id, "w": workspace_id, "code": error_code},
    )


# ------------------------------------------------------------------ merges
_APPROVED = text(
    """
    SELECT id, workspace_id, node_id, duplicate_node_id FROM kg_merge_candidates
    WHERE status = 'approved' AND (CAST(:w AS uuid) IS NULL OR workspace_id = CAST(:w AS uuid))
    ORDER BY updated_at, id LIMIT :limit
    FOR UPDATE SKIP LOCKED
    """
)


async def run_merges(
    session: AsyncSession, workspace_id: UUID | None = None, limit: int = 50
) -> int:
    """Execute approved merge candidates (re-point edges and evidence, mark merged)."""
    merged = 0
    for cand in (await session.execute(_APPROVED, {"w": workspace_id, "limit": limit})).all():
        ws, keep, dup = cand.workspace_id, cand.node_id, cand.duplicate_node_id
        status = {
            r.id: r.status
            for r in await session.execute(
                text("SELECT id, status FROM kg_nodes WHERE workspace_id = :w AND id IN (:a, :b)"),
                {"w": ws, "a": keep, "b": dup},
            )
        }
        if status.get(keep) != "active" or status.get(dup) != "active":
            await session.execute(
                text("UPDATE kg_merge_candidates SET status = 'dismissed' WHERE id = :id"),
                {"id": cand.id},
            )
            continue
        touched = await _merge_nodes(session, ws, keep, dup)
        await session.execute(
            text("UPDATE kg_merge_candidates SET status = 'merged' WHERE id = :id"), {"id": cand.id}
        )
        await session.execute(
            text(
                "UPDATE kg_merge_candidates SET status = 'dismissed' WHERE workspace_id = :w "
                "AND status = 'open' AND (node_id = :d OR duplicate_node_id = :d)"
            ),
            {"w": ws, "d": dup},
        )
        await recompute(session, ws, [keep], touched)
        merged += 1
    return merged


async def _merge_nodes(session: AsyncSession, ws: UUID, keep: UUID, dup: UUID) -> set[UUID]:
    edges = (
        await session.execute(
            text(
                "SELECT id, source_node_id, target_node_id, type, status, decided_by, decided_at "
                "FROM kg_edges WHERE workspace_id = :w "
                "AND (source_node_id = :d OR target_node_id = :d)"
            ),
            {"w": ws, "d": dup},
        )
    ).all()
    touched: set[UUID] = set()
    for edge in edges:
        source = keep if edge.source_node_id == dup else edge.source_node_id
        target = keep if edge.target_node_id == dup else edge.target_node_id
        if source == target:
            await session.execute(text("DELETE FROM kg_edges WHERE id = :id"), {"id": edge.id})
            continue
        existing = (
            await session.execute(
                text(
                    "SELECT id, status, decided_by FROM kg_edges WHERE workspace_id = :w "
                    "AND source_node_id = :s AND target_node_id = :t AND type = :type"
                ),
                {"w": ws, "s": source, "t": target, "type": edge.type},
            )
        ).first()
        if existing is None:
            await session.execute(
                text("UPDATE kg_edges SET source_node_id = :s, target_node_id = :t WHERE id = :id"),
                {"s": source, "t": target, "id": edge.id},
            )
            touched.add(edge.id)
            continue
        await session.execute(
            text("UPDATE kg_evidence SET edge_id = :keep WHERE edge_id = :old"),
            {"keep": existing.id, "old": edge.id},
        )
        if edge.decided_by is not None and existing.decided_by is None:
            await session.execute(
                text(
                    "UPDATE kg_edges SET status = :status, decided_by = :by, decided_at = :at "
                    "WHERE id = :id"
                ),
                {
                    "status": edge.status,
                    "by": edge.decided_by,
                    "at": edge.decided_at,
                    "id": existing.id,
                },
            )
        await session.execute(text("DELETE FROM kg_edges WHERE id = :id"), {"id": edge.id})
        touched.add(existing.id)
    await session.execute(
        text("UPDATE kg_evidence SET node_id = :keep WHERE node_id = :dup"),
        {"keep": keep, "dup": dup},
    )
    row = (
        await session.execute(
            text("SELECT name, normalized_name, aliases, properties FROM kg_nodes WHERE id = :d"),
            {"d": dup},
        )
    ).one()
    keep_row = (
        await session.execute(
            text("SELECT aliases, properties FROM kg_nodes WHERE id = :k"), {"k": keep}
        )
    ).one()
    aliases = list(dict.fromkeys([*keep_row.aliases, row.name, *row.aliases]))[:32]
    props = dict(keep_row.properties or {})
    keys = set(props.get("alias_keys") or [])
    keys |= {row.normalized_name, *((row.properties or {}).get("alias_keys") or [])}
    props["alias_keys"] = sorted(keys)[:64]
    await session.execute(
        text("UPDATE kg_nodes SET aliases = :a, properties = CAST(:p AS jsonb) WHERE id = :k"),
        {"a": aliases, "p": json.dumps(props), "k": keep},
    )
    await session.execute(
        text("UPDATE kg_nodes SET status = 'merged', merged_into_id = :k WHERE id = :d"),
        {"k": keep, "d": dup},
    )
    return touched


# ------------------------------------------------------------------ export
async def export_graph(session: AsyncSession, workspace_id: UUID) -> dict[str, Any]:
    """Contract section 3 export: active nodes, inferred/confirmed edges, metadata."""
    nodes = [
        {"id": str(r.id), "type": r.type, "name": r.name}
        for r in await session.execute(
            text(
                "SELECT id, type, name FROM kg_nodes WHERE workspace_id = :w AND status = 'active' "
                "ORDER BY id"
            ),
            {"w": workspace_id},
        )
    ]
    edges = [
        {
            "source": str(r.source_node_id),
            "target": str(r.target_node_id),
            "type": r.type,
            "status": r.status,
            "confidence": round(float(r.confidence), 4),
        }
        for r in await session.execute(
            text(
                """
                SELECT e.source_node_id, e.target_node_id, e.type, e.status, e.confidence
                FROM kg_edges e
                JOIN kg_nodes s ON s.id = e.source_node_id AND s.status = 'active'
                JOIN kg_nodes t ON t.id = e.target_node_id AND t.status = 'active'
                WHERE e.workspace_id = :w AND e.status IN ('inferred', 'confirmed')
                ORDER BY e.id
                """
            ),
            {"w": workspace_id},
        )
    ]
    by_status: dict[str, int] = {}
    for edge in edges:
        by_status[edge["status"]] = by_status.get(edge["status"], 0) + 1
    return {
        "nodes": nodes,
        "edges": edges,
        "meta": {
            "workspace_id": str(workspace_id),
            "generated_at": datetime.now(UTC).isoformat(),
            "extractor": EXTRACTOR_VERSION,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "edges_by_status": by_status,
            "note": "inferred edges are unverified extractions; confirmed = structural or user",
        },
    }
