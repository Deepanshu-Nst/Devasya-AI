"""Workspace routes."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.schemas import Paginated, WorkspaceCreate, WorkspaceSummary
from devasya_api.services import workspaces

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("", response_model=Paginated[WorkspaceSummary])
async def list_workspaces(
    principal: PrincipalDep,
    session: TenantSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[WorkspaceSummary]:
    return await workspaces.list_workspaces_page(session, principal.user_id, limit, cursor)


@router.post("", response_model=WorkspaceSummary, status_code=201)
async def create_workspace(
    body: WorkspaceCreate, principal: PrincipalDep, session: TenantSession
) -> WorkspaceSummary:
    return await workspaces.create_workspace(session, principal, body.name)


@router.get("/{workspace_id}", response_model=WorkspaceSummary)
async def get_workspace(
    workspace_id: UUID, principal: PrincipalDep, session: TenantSession
) -> WorkspaceSummary:
    return await workspaces.get_workspace(session, principal.user_id, workspace_id)
