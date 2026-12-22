"""Workspace search (contract section 6). The workspace id comes from the path only."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.core.config import Settings
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.search import SearchRequest, SearchResponse, to_response
from devasya_api.knowledge.providers import AsyncEmbedder, AsyncReranker
from devasya_api.retrieval import retrieve

router = APIRouter(prefix="/workspaces/{workspace_id}/search", tags=["search"])


@router.post("", response_model=SearchResponse)
async def search(
    workspace_id: UUID,
    body: SearchRequest,
    request: Request,
    principal: PrincipalDep,
    session: TenantSession,
) -> SearchResponse:
    state = request.app.state
    settings: Settings = state.settings
    embedder: AsyncEmbedder | None = getattr(state, "embedder", None)
    reranker: AsyncReranker | None = getattr(state, "reranker", None)
    result = await retrieve(
        session,
        user_id=principal.user_id,
        workspace_id=workspace_id,
        query=body.query,
        top_k=body.top_k,
        page_ids=body.page_ids,
        mode=body.mode,
        rerank=body.rerank,
        embedder=embedder,
        reranker=reranker,
        settings=settings,
    )
    return to_response(workspace_id, result)
