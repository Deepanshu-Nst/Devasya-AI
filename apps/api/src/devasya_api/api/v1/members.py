"""Workspace member management routes."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.members import Member, MemberRoleUpdate
from devasya_api.domain.roles import Role
from devasya_api.domain.schemas import Paginated
from devasya_api.services import members

router = APIRouter(prefix="/workspaces/{workspace_id}/members", tags=["members"])


@router.get("", response_model=Paginated[Member])
async def list_members(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[Member]:
    return await members.list_members(session, principal.user_id, workspace_id, limit, cursor)


@router.patch("/{user_id}", response_model=Member)
async def update_member(
    workspace_id: UUID,
    user_id: UUID,
    body: MemberRoleUpdate,
    principal: PrincipalDep,
    session: TenantSession,
) -> Member:
    return await members.update_member_role(
        session, principal.user_id, workspace_id, user_id, Role(body.role)
    )


@router.delete("/{user_id}", status_code=204)
async def remove_member(
    workspace_id: UUID, user_id: UUID, principal: PrincipalDep, session: TenantSession
) -> Response:
    await members.remove_member(session, principal.user_id, workspace_id, user_id)
    return Response(status_code=204)
