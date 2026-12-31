"""Page routes. The workspace id comes from the path only, never from a body."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.schemas import (
    PageCreate,
    PageDetail,
    PageNode,
    PageOrigin,
    PageUpdate,
    Paginated,
    RecentPages,
)
from devasya_api.services import pages

router = APIRouter(prefix="/workspaces/{workspace_id}/pages", tags=["pages"])


@router.get("/tree", response_model=Paginated[PageNode])
async def page_tree(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    parent_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[PageNode]:
    return await pages.list_children(
        session, principal.user_id, workspace_id, parent_id, limit, cursor
    )


@router.post("", response_model=PageDetail, status_code=201)
async def create_page(
    workspace_id: UUID, body: PageCreate, principal: PrincipalDep, session: TenantSession
) -> PageDetail:
    return await pages.create_page(session, principal, workspace_id, body)


@router.get("/recent", response_model=RecentPages)
async def recent_pages(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    origin: PageOrigin | None = None,
) -> RecentPages:
    """Pages ordered by their latest title or content change (M9 Home and Capture)."""
    return await pages.recent_pages(session, principal.user_id, workspace_id, limit, origin)


@router.get("/{page_id}", response_model=PageDetail)
async def get_page(
    workspace_id: UUID, page_id: UUID, principal: PrincipalDep, session: TenantSession
) -> PageDetail:
    return await pages.get_page(session, principal.user_id, workspace_id, page_id)


@router.patch("/{page_id}", response_model=PageDetail)
async def update_page(
    workspace_id: UUID,
    page_id: UUID,
    body: PageUpdate,
    principal: PrincipalDep,
    session: TenantSession,
) -> PageDetail:
    return await pages.update_page(session, principal, workspace_id, page_id, body)


@router.delete("/{page_id}", status_code=204)
async def archive_page(
    workspace_id: UUID, page_id: UUID, principal: PrincipalDep, session: TenantSession
) -> Response:
    await pages.archive_page(session, principal, workspace_id, page_id)
    return Response(status_code=204)
