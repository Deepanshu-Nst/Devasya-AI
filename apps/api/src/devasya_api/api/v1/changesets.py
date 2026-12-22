"""Changeset routes (contract section 4). The workspace id comes from the path only."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.domain.changesets import (
    ChangesetDetail,
    ChangesetStatus,
    ChangesetSummary,
    UndoResponse,
)
from devasya_api.domain.schemas import Paginated
from devasya_api.services.changesets import ChangesetService, build_changeset_service

router = APIRouter(prefix="/workspaces/{workspace_id}/changesets", tags=["changesets"])


def changeset_service(request: Request) -> ChangesetService:
    """The process-wide service. ``app.state.changeset_service`` wins (agent worker wiring)."""
    state = request.app.state
    service: ChangesetService | None = getattr(state, "changeset_service", None)
    if service is None:
        service = build_changeset_service(state)
        state.changeset_service = service
    return service


@router.get("", response_model=Paginated[ChangesetSummary])
async def list_changesets(
    workspace_id: UUID,
    request: Request,
    principal: PrincipalDep,
    status: ChangesetStatus | None = None,
    run_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[ChangesetSummary]:
    return await changeset_service(request).list_changesets(
        principal.user_id, workspace_id, status=status, run_id=run_id, limit=limit, cursor=cursor
    )


@router.get("/{changeset_id}", response_model=ChangesetDetail)
async def get_changeset(
    workspace_id: UUID, changeset_id: UUID, request: Request, principal: PrincipalDep
) -> ChangesetDetail:
    return await changeset_service(request).get(principal.user_id, workspace_id, changeset_id)


@router.post("/{changeset_id}/approve", response_model=ChangesetDetail)
async def approve_changeset(
    workspace_id: UUID, changeset_id: UUID, request: Request, principal: PrincipalDep
) -> ChangesetDetail:
    return await changeset_service(request).approve(principal.user_id, workspace_id, changeset_id)


@router.post("/{changeset_id}/reject", response_model=ChangesetDetail)
async def reject_changeset(
    workspace_id: UUID, changeset_id: UUID, request: Request, principal: PrincipalDep
) -> ChangesetDetail:
    return await changeset_service(request).reject(principal.user_id, workspace_id, changeset_id)


@router.post("/{changeset_id}/undo", response_model=UndoResponse, status_code=201)
async def undo_changeset(
    workspace_id: UUID, changeset_id: UUID, request: Request, principal: PrincipalDep
) -> UndoResponse:
    return await changeset_service(request).undo(principal.user_id, workspace_id, changeset_id)
