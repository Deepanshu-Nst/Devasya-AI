"""Graph read and decision services for the API (``devasya_app`` tenant session, RLS).

Membership is checked first (non-members get 404, like every workspace route); decisions
need the editor or owner role (403 otherwise; the RLS policies enforce the same). Every
query also filters by the workspace id. ``kg_nodes.name_embedding`` is never selected
(``devasya_app`` has no privilege on it).
"""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError, ForbiddenError, NotFoundError
from devasya_api.domain.graph import (
    GraphEdge,
    GraphEdgeDetail,
    GraphEvidenceItem,
    GraphEvidenceView,
    GraphFactView,
    GraphInsights,
    GraphNode,
    GraphNodeDetail,
    GraphRetrieval,
    GraphStats,
    LinkedEntityView,
    MergeCandidate,
    PageExtractionCounts,
    Subgraph,
)
from devasya_api.domain.roles import Permission, Role
from devasya_api.domain.schemas import Paginated
from devasya_api.domain.search import citation_route, excerpt_of
from devasya_api.graph.analytics import workspace_insights
from devasya_api.graph.retrieval import graph_retrieve
from devasya_api.graph.text import normalize_name
from devasya_api.services import events
from devasya_api.services.access import require_permission
from devasya_api.services.pagination import decode_int_cursor, encode_cursor

_UUID_ARRAY = ARRAY(PG_UUID(as_uuid=True))
MAX_REBUILD_PAGES = 2000
MAX_EVIDENCE_ITEMS = 50

NODE_COLUMNS = (
    "n.id, n.type, n.custom_type, n.name, n.aliases, n.summary, n.confidence, n.mention_count, "
    "n.page_id, n.extraction_method, n.model_version, n.created_at, n.updated_at"
)
EDGE_COLUMNS = (
    "e.id, e.source_node_id, e.target_node_id, e.type, e.status, e.basis, e.confidence, "
    "e.weight, e.extraction_method, e.model_version, e.decided_at"
)


class ConflictError(AppError):
    code = "conflict"
    status_code = 409

    def __init__(self, message: str) -> None:
        super().__init__(message)


def to_node(row: Any) -> GraphNode:
    return GraphNode(
        id=row.id,
        type=row.type,
        custom_type=row.custom_type,
        name=row.name,
        aliases=list(row.aliases or []),
        summary=row.summary or "",
        confidence=round(float(row.confidence), 4),
        mention_count=int(row.mention_count),
        page_id=row.page_id,
        extraction_method=row.extraction_method,
        model_version=row.model_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def to_edge(row: Any) -> GraphEdge:
    return GraphEdge(
        id=row.id,
        source_node_id=row.source_node_id,
        target_node_id=row.target_node_id,
        type=row.type,
        status=row.status,
        basis=row.basis,
        confidence=round(float(row.confidence), 4),
        weight=float(row.weight),
        extraction_method=row.extraction_method,
        model_version=row.model_version,
        decided_at=row.decided_at,
    )


async def read_access(session: AsyncSession, user_id: UUID, workspace_id: UUID) -> Role:
    return await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)


# ------------------------------------------------------------------ stats / nodes
async def stats(session: AsyncSession, user_id: UUID, workspace_id: UUID) -> GraphStats:
    await read_access(session, user_id, workspace_id)
    w = {"w": workspace_id}
    nodes = {
        r.type: int(r.n)
        for r in await session.execute(
            text(
                "SELECT type, count(*) AS n FROM kg_nodes WHERE workspace_id = :w "
                "AND status = 'active' GROUP BY type ORDER BY type"
            ),
            w,
        )
    }
    edges = {
        r.status: int(r.n)
        for r in await session.execute(
            text(
                "SELECT e.status, count(*) AS n FROM kg_edges e WHERE e.workspace_id = :w "
                "AND e.status <> 'deleted' GROUP BY e.status ORDER BY e.status"
            ),
            w,
        )
    }
    pages = PageExtractionCounts()
    extractor: dict[str, int] = {}
    classifier: set[str] = set()
    content: dict[str, int] = {}
    for r in await session.execute(
        text(
            "SELECT status, extractor_version, classifier_version, content_type, count(*) AS n "
            "FROM kg_page_state WHERE workspace_id = :w "
            "GROUP BY status, extractor_version, classifier_version, content_type"
        ),
        w,
    ):
        setattr(pages, r.status, getattr(pages, r.status) + int(r.n))
        if r.extractor_version:
            extractor[r.extractor_version] = extractor.get(r.extractor_version, 0) + int(r.n)
        if r.classifier_version:
            classifier.add(r.classifier_version)
        if r.content_type:
            content[r.content_type] = content.get(r.content_type, 0) + int(r.n)
    pending = (
        await session.execute(
            text(
                "SELECT count(*) FROM pages p WHERE p.workspace_id = :w AND p.archived_at IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM kg_page_state s WHERE s.page_id = p.id)"
            ),
            w,
        )
    ).scalar_one()
    pages.pending += int(pending)
    versions = sorted(
        {
            r.model_version
            for r in await session.execute(
                text(
                    "SELECT DISTINCT model_version FROM kg_nodes WHERE workspace_id = :w "
                    "AND status = 'active' LIMIT 20"
                ),
                w,
            )
        }
    )
    return GraphStats(
        nodes_by_type=nodes,
        edges_by_status=edges,
        pages=pages,
        extractor_version=max(extractor, key=lambda v: (extractor[v], v)) if extractor else None,
        extractor_versions=sorted(extractor),
        model_versions=versions,
        classifier_versions=sorted(classifier),
        content_types=content,
    )


async def list_nodes(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    *,
    q: str | None,
    node_type: str | None,
    limit: int,
    cursor: str | None,
) -> Paginated[GraphNode]:
    await read_access(session, user_id, workspace_id)
    params: dict[str, Any] = {"w": workspace_id, "limit": limit + 1}
    where = ["n.workspace_id = :w", "n.status = 'active'"]
    if node_type:
        where.append("n.type = :type")
        params["type"] = node_type
    if q:
        norm = normalize_name(q)
        if not norm:
            return Paginated(items=[], next_cursor=None)
        where.append(
            "(n.normalized_name % :q OR n.normalized_name LIKE :like OR n.name ILIKE :like)"
        )
        params["q"] = norm
        params["like"] = "%" + norm.replace("\\", "").replace("%", "").replace("_", "") + "%"
    if cursor:
        mentions, last_id = decode_int_cursor(cursor)
        where.append("(n.mention_count, n.id) < (:cm, :cid)")
        params.update(cm=mentions, cid=last_id)
    statement = text(
        f"SELECT {NODE_COLUMNS} FROM kg_nodes n WHERE {' AND '.join(where)} "  # noqa: S608
        "ORDER BY n.mention_count DESC, n.id DESC LIMIT :limit"
    )
    rows = (await session.execute(statement, params)).all()
    items = [to_node(r) for r in rows[:limit]]
    next_cursor = (
        encode_cursor(items[-1].mention_count, items[-1].id)
        if len(rows) > limit and items
        else None
    )
    return Paginated(items=items, next_cursor=next_cursor)


async def _node(session: AsyncSession, workspace_id: UUID, node_id: UUID) -> GraphNode:
    row = (
        await session.execute(
            text(
                f"SELECT {NODE_COLUMNS} FROM kg_nodes n "  # noqa: S608
                "WHERE n.workspace_id = :w AND n.id = :id AND n.status = 'active'"
            ),
            {"w": workspace_id, "id": node_id},
        )
    ).first()
    if row is None:
        raise NotFoundError("Graph node not found.")
    return to_node(row)


async def _evidence(
    session: AsyncSession,
    workspace_id: UUID,
    *,
    node_id: UUID | None = None,
    edge_id: UUID | None = None,
) -> list[GraphEvidenceItem]:
    column = "node_id" if node_id is not None else "edge_id"
    rows = await session.execute(
        text(
            f"""
            SELECT ev.page_id, p.title, ev.source_block_id, ev.snippet, ev.confidence,
                   ev.extraction_method, ev.model_version
            FROM kg_evidence ev
            JOIN pages p ON p.id = ev.page_id AND p.workspace_id = ev.workspace_id
            WHERE ev.workspace_id = :w AND ev.{column} = :id AND p.archived_at IS NULL
            ORDER BY ev.confidence DESC, ev.id LIMIT :limit
            """  # noqa: S608 - column is one of two constants
        ),
        {"w": workspace_id, "id": node_id or edge_id, "limit": MAX_EVIDENCE_ITEMS},
    )
    return [
        GraphEvidenceItem(
            page_id=r.page_id,
            page_title=r.title,
            route=citation_route(workspace_id, r.page_id, r.source_block_id),
            source_block_id=r.source_block_id,
            snippet=excerpt_of(r.snippet),
            confidence=round(float(r.confidence), 4),
            extraction_method=r.extraction_method,
            model_version=r.model_version,
        )
        for r in rows
    ]


async def node_detail(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, node_id: UUID
) -> GraphNodeDetail:
    await read_access(session, user_id, workspace_id)
    node = await _node(session, workspace_id, node_id)
    evidence = await _evidence(session, workspace_id, node_id=node_id)
    degree = (
        await session.execute(
            text(
                "SELECT count(*) FROM kg_edges WHERE workspace_id = :w "
                "AND status IN ('inferred', 'confirmed') "
                "AND (source_node_id = :id OR target_node_id = :id)"
            ),
            {"w": workspace_id, "id": node_id},
        )
    ).scalar_one()
    pages = len({e.page_id for e in evidence})
    explanation = (
        f"{node.type.capitalize()} extracted by {node.model_version} from {len(evidence)} "
        f"block(s) on {pages} page(s). Its relationships are inferred unless marked confirmed "
        "(structural or confirmed by a person)."
        if node.type != "page"
        else "Page node (structural): created from the page itself."
    )
    return GraphNodeDetail(
        node=node, evidence=evidence, degree=int(degree), explanation=explanation
    )


async def neighborhood(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    node_id: UUID,
    *,
    depth: int,
    limit: int,
    edge_status: str | None,
    settings: Settings,
) -> Subgraph:
    await read_access(session, user_id, workspace_id)
    await _node(session, workspace_id, node_id)
    limit = max(1, min(limit, settings.graph_max_nodes))
    depth = max(1, min(depth, 2, settings.graph_max_depth))
    statuses = [edge_status] if edge_status else ["inferred", "confirmed"]
    await session.execute(
        text("SELECT set_config('statement_timeout', :v, true)"),
        {"v": str(settings.graph_query_timeout_ms)},
    )
    seen: set[UUID] = {node_id}
    frontier = [node_id]
    edges: dict[UUID, Any] = {}
    truncated = False
    for _ in range(depth):
        if not frontier:
            break
        rows = (
            await session.execute(
                text(
                    f"""
                    SELECT {EDGE_COLUMNS} FROM kg_edges e
                    JOIN kg_nodes s ON s.id = e.source_node_id AND s.status = 'active'
                    JOIN kg_nodes t ON t.id = e.target_node_id AND t.status = 'active'
                    WHERE e.workspace_id = :w AND e.status = ANY(:statuses)
                      AND (e.source_node_id = ANY(:f) OR e.target_node_id = ANY(:f))
                    ORDER BY e.confidence DESC, e.id LIMIT :cap
                    """  # noqa: S608
                ).bindparams(bindparam("f", type_=_UUID_ARRAY)),
                {"w": workspace_id, "statuses": statuses, "f": frontier, "cap": limit * 4},
            )
        ).all()
        nxt: list[UUID] = []
        for r in rows:
            for other in (r.source_node_id, r.target_node_id):
                if other in seen:
                    continue
                if len(seen) >= limit:
                    truncated = True
                    break
                seen.add(other)
                nxt.append(other)
            if r.source_node_id in seen and r.target_node_id in seen:
                edges[r.id] = r
        frontier = nxt
    node_rows = await session.execute(
        text(
            f"SELECT {NODE_COLUMNS} FROM kg_nodes n WHERE n.workspace_id = :w "  # noqa: S608
            "AND n.status = 'active' AND n.id = ANY(:ids)"
        ).bindparams(bindparam("ids", type_=_UUID_ARRAY)),
        {"w": workspace_id, "ids": sorted(seen, key=str)},
    )
    nodes = sorted((to_node(r) for r in node_rows), key=lambda n: (n.id != node_id, str(n.id)))
    return Subgraph(
        nodes=nodes,
        edges=sorted((to_edge(r) for r in edges.values()), key=lambda e: str(e.id)),
        truncated=truncated,
    )


# ------------------------------------------------------------------ edges
async def _edge_row(session: AsyncSession, workspace_id: UUID, edge_id: UUID) -> Any:
    row = (
        await session.execute(
            text(
                f"SELECT {EDGE_COLUMNS} FROM kg_edges e "  # noqa: S608
                "WHERE e.workspace_id = :w AND e.id = :id AND e.status <> 'deleted'"
            ),
            {"w": workspace_id, "id": edge_id},
        )
    ).first()
    if row is None:
        raise NotFoundError("Graph edge not found.")
    return row


async def edge_detail(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, edge_id: UUID
) -> GraphEdgeDetail:
    await read_access(session, user_id, workspace_id)
    edge = to_edge(await _edge_row(session, workspace_id, edge_id))
    nodes = {
        r.id: to_node(r)
        for r in await session.execute(
            text(
                f"SELECT {NODE_COLUMNS} FROM kg_nodes n "  # noqa: S608
                "WHERE n.workspace_id = :w AND n.id IN (:a, :b)"
            ),
            {"w": workspace_id, "a": edge.source_node_id, "b": edge.target_node_id},
        )
    }
    if edge.source_node_id not in nodes or edge.target_node_id not in nodes:
        raise NotFoundError("Graph edge not found.")
    evidence = await _evidence(session, workspace_id, edge_id=edge_id)
    explanation = {
        "inferred": "Inferred: extracted from the evidence below by "
        f"{edge.model_version}; not verified by a person.",
        "confirmed": (
            "Confirmed by a person."
            if edge.basis == "user" or edge.decided_at
            else "Confirmed: follows from the page structure (nesting or an explicit link)."
        ),
        "rejected": "Rejected by a person; not used for answers.",
        "deleted": "Retired: no evidence remains.",
    }[edge.status]
    return GraphEdgeDetail(
        edge=edge,
        source=nodes[edge.source_node_id],
        target=nodes[edge.target_node_id],
        evidence=evidence,
        explanation=explanation,
    )


async def decide_edge(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, edge_id: UUID, decision: str
) -> GraphEdge:
    await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
    await _edge_row(session, workspace_id, edge_id)
    status = "confirmed" if decision == "confirm" else "rejected"
    row = (
        await session.execute(
            text(
                f"""
                UPDATE kg_edges e SET status = :status, decided_by = :u, decided_at = now()
                WHERE e.workspace_id = :w AND e.id = :id AND e.status <> 'deleted'
                RETURNING {EDGE_COLUMNS}
                """  # noqa: S608
            ),
            {"status": status, "u": user_id, "w": workspace_id, "id": edge_id},
        )
    ).first()
    if row is None:
        raise ForbiddenError
    return to_edge(row)


# ------------------------------------------------------------------ merge candidates
async def merge_candidates(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, status: str | None, limit: int = 100
) -> list[MergeCandidate]:
    await read_access(session, user_id, workspace_id)
    rows = (
        await session.execute(
            text(
                """
                SELECT id, node_id, duplicate_node_id, score, reasons, status, decided_at,
                       created_at
                FROM kg_merge_candidates
                WHERE workspace_id = :w AND (CAST(:status AS text) IS NULL OR status = :status)
                ORDER BY score DESC, created_at, id LIMIT :limit
                """
            ),
            {"w": workspace_id, "status": status, "limit": limit},
        )
    ).all()
    ids = sorted({r.node_id for r in rows} | {r.duplicate_node_id for r in rows}, key=str)
    nodes = {}
    if ids:
        nodes = {
            r.id: to_node(r)
            for r in await session.execute(
                text(
                    f"SELECT {NODE_COLUMNS} FROM kg_nodes n "  # noqa: S608
                    "WHERE n.workspace_id = :w AND n.id = ANY(:ids)"
                ).bindparams(bindparam("ids", type_=_UUID_ARRAY)),
                {"w": workspace_id, "ids": ids},
            )
        }
    return [
        MergeCandidate(
            id=r.id,
            node_id=r.node_id,
            duplicate_node_id=r.duplicate_node_id,
            node=nodes[r.node_id],
            duplicate=nodes[r.duplicate_node_id],
            score=round(float(r.score), 4),
            reasons=dict(r.reasons or {}),
            status=r.status,
            decided_at=r.decided_at,
            created_at=r.created_at,
        )
        for r in rows
        if r.node_id in nodes and r.duplicate_node_id in nodes
    ]


async def decide_merge(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, candidate_id: UUID, decision: str
) -> MergeCandidate:
    await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
    current = (
        await session.execute(
            text("SELECT status FROM kg_merge_candidates WHERE workspace_id = :w AND id = :id"),
            {"w": workspace_id, "id": candidate_id},
        )
    ).first()
    if current is None:
        raise NotFoundError("Merge candidate not found.")
    if current.status != "open":
        raise ConflictError("This merge candidate was already decided.")
    status = "approved" if decision == "approve" else "dismissed"
    await session.execute(
        text(
            "UPDATE kg_merge_candidates SET status = :status, decided_by = :u, decided_at = now() "
            "WHERE workspace_id = :w AND id = :id AND status = 'open'"
        ),
        {"status": status, "u": user_id, "w": workspace_id, "id": candidate_id},
    )
    [candidate] = [
        c
        for c in await merge_candidates(session, user_id, workspace_id, None, limit=1000)
        if c.id == candidate_id
    ]
    return candidate


# ------------------------------------------------------------------ insights / query
async def insights(session: AsyncSession, user_id: UUID, workspace_id: UUID) -> GraphInsights:
    await read_access(session, user_id, workspace_id)
    started = time.perf_counter()
    try:
        result = await workspace_insights(session, workspace_id)
    except TimeoutError:
        raise AppError(
            "Graph analytics took too long.", code="graph_timeout", status_code=504
        ) from None
    return GraphInsights(
        central_entities=result.central,
        communities=result.communities,
        knowledge_gaps=result.gaps,
        contradictions=result.contradictions,
        related_projects=result.related_projects,
        node_count=result.node_count,
        edge_count=result.edge_count,
        truncated=result.truncated,
        computed_ms=round((time.perf_counter() - started) * 1000, 1),
    )


async def query(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    *,
    question: str,
    depth: int | None,
    limit: int | None,
    settings: Settings,
) -> GraphRetrieval:
    await read_access(session, user_id, workspace_id)
    result = await graph_retrieve(
        session,
        workspace_id=workspace_id,
        question=question,
        settings=settings,
        depth=depth,
        limit=limit,
    )
    return GraphRetrieval(
        entities=[
            LinkedEntityView(id=e.id, type=e.type, name=e.name, score=e.score)
            for e in result.entities
        ],
        facts=[
            GraphFactView(
                edge_id=f.edge_id,
                source_id=f.source_id,
                source=f.source,
                type=f.type,
                target_id=f.target_id,
                target=f.target,
                status=f.status,
                confidence=f.confidence,
                depth=f.depth,
            )
            for f in result.facts
        ],
        paths=list(dict.fromkeys(e.via for e in result.evidence if e.via)),
        evidence=[
            GraphEvidenceView(
                block_id=e.block.block_id,
                page_id=e.block.page_id,
                page_title=e.block.page_title,
                source_block_id=e.block.source_block_id,
                heading_path=list(e.block.heading_path),
                excerpt=excerpt_of(e.block.text),
                route=citation_route(workspace_id, e.block.page_id, e.block.source_block_id),
                score=e.score,
                via=e.via,
                fact_status=e.fact_status,
            )
            for e in result.evidence
        ],
        depth=result.depth,
        truncated=result.truncated,
        timings_ms=result.timings_ms,
    )


async def request_rebuild(
    session: AsyncSession, user_id: UUID, workspace_id: UUID
) -> dict[str, int]:
    """Owner only: queue ``page.index.requested`` (reason ``rebuild``) for active pages; the
    worker re-embeds changed blocks and re-extracts every page's graph."""
    role = await read_access(session, user_id, workspace_id)
    if role is not Role.OWNER:
        raise ForbiddenError
    rows = await session.execute(
        text(
            "SELECT id FROM pages WHERE workspace_id = :w AND archived_at IS NULL "
            "ORDER BY id LIMIT :limit"
        ),
        {"w": workspace_id, "limit": MAX_REBUILD_PAGES},
    )
    queued = 0
    for (page_id,) in rows.all():
        await events.record_event(
            session,
            workspace_id=workspace_id,
            actor_user_id=user_id,
            aggregate_type="page",
            aggregate_id=page_id,
            event_type="page.index.requested",
            payload={"page_id": page_id, "reason": "rebuild"},
        )
        queued += 1
    return {"queued": queued}
