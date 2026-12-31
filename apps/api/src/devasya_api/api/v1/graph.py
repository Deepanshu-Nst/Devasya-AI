"""Knowledge graph routes (m6-m8-integration-contract.md section 3). Owned by the graph work.

Any member reads; editors and owners decide (confirm/reject edges, approve/dismiss merge
candidates); owners request a rebuild. Non-members get 404. The workspace id comes from the
path only.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.core.config import Settings
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.graph import (
    EdgeDecision,
    GraphEdge,
    GraphEdgeDetail,
    GraphInsights,
    GraphNode,
    GraphNodeDetail,
    GraphQuery,
    GraphRetrieval,
    GraphStats,
    MergeCandidate,
    MergeDecision,
    Subgraph,
)
from devasya_api.domain.schemas import Paginated
from devasya_api.graph import service

router = APIRouter(prefix="/workspaces/{workspace_id}/graph", tags=["graph"])

NodeType = Literal[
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
]


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("/stats", response_model=GraphStats)
async def graph_stats(
    workspace_id: UUID, principal: PrincipalDep, session: TenantSession
) -> GraphStats:
    return await service.stats(session, principal.user_id, workspace_id)


@router.get("/nodes", response_model=Paginated[GraphNode])
async def list_nodes(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    q: Annotated[str | None, Query(max_length=200)] = None,
    type: Annotated[NodeType | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[GraphNode]:
    return await service.list_nodes(
        session, principal.user_id, workspace_id, q=q, node_type=type, limit=limit, cursor=cursor
    )


@router.get("/nodes/{node_id}", response_model=GraphNodeDetail)
async def node_detail(
    workspace_id: UUID, node_id: UUID, principal: PrincipalDep, session: TenantSession
) -> GraphNodeDetail:
    return await service.node_detail(session, principal.user_id, workspace_id, node_id)


@router.get("/nodes/{node_id}/neighborhood", response_model=Subgraph)
async def node_neighborhood(
    workspace_id: UUID,
    node_id: UUID,
    request: Request,
    principal: PrincipalDep,
    session: TenantSession,
    depth: Annotated[int, Query(ge=1, le=2)] = 1,
    limit: Annotated[int, Query(ge=1, le=500)] = 60,
    edge_status: Annotated[Literal["inferred", "confirmed", "rejected"] | None, Query()] = None,
) -> Subgraph:
    return await service.neighborhood(
        session,
        principal.user_id,
        workspace_id,
        node_id,
        depth=depth,
        limit=limit,
        edge_status=edge_status,
        settings=_settings(request),
    )


@router.get("/edges/{edge_id}", response_model=GraphEdgeDetail)
async def edge_detail(
    workspace_id: UUID, edge_id: UUID, principal: PrincipalDep, session: TenantSession
) -> GraphEdgeDetail:
    return await service.edge_detail(session, principal.user_id, workspace_id, edge_id)


@router.post("/edges/{edge_id}/decision", response_model=GraphEdge)
async def decide_edge(
    workspace_id: UUID,
    edge_id: UUID,
    body: EdgeDecision,
    principal: PrincipalDep,
    session: TenantSession,
) -> GraphEdge:
    return await service.decide_edge(
        session, principal.user_id, workspace_id, edge_id, body.decision
    )


@router.get("/merge-candidates", response_model=list[MergeCandidate])
async def merge_candidates(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    status: Annotated[Literal["open", "approved", "merged", "dismissed"] | None, Query()] = "open",
) -> list[MergeCandidate]:
    return await service.merge_candidates(session, principal.user_id, workspace_id, status)


@router.post("/merge-candidates/{candidate_id}/decision", response_model=MergeCandidate)
async def decide_merge(
    workspace_id: UUID,
    candidate_id: UUID,
    body: MergeDecision,
    principal: PrincipalDep,
    session: TenantSession,
) -> MergeCandidate:
    return await service.decide_merge(
        session, principal.user_id, workspace_id, candidate_id, body.decision
    )


@router.get("/insights", response_model=GraphInsights)
async def graph_insights(
    workspace_id: UUID, principal: PrincipalDep, session: TenantSession
) -> GraphInsights:
    return await service.insights(session, principal.user_id, workspace_id)


@router.post("/query", response_model=GraphRetrieval)
async def graph_query(
    workspace_id: UUID,
    body: GraphQuery,
    request: Request,
    principal: PrincipalDep,
    session: TenantSession,
) -> GraphRetrieval:
    return await service.query(
        session,
        principal.user_id,
        workspace_id,
        question=body.question,
        depth=body.depth,
        limit=body.limit,
        settings=_settings(request),
    )


@router.post("/rebuild", status_code=202)
async def graph_rebuild(
    workspace_id: UUID, principal: PrincipalDep, session: TenantSession
) -> dict[str, int]:
    return await service.request_rebuild(session, principal.user_id, workspace_id)
