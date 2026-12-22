"""Invitation routes: owner management plus token preview/accept for any signed-in user."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from devasya_api.api.dependencies import SettingsDep
from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.auth.email_verification import EmailVerifier, bearer_token, get_email_verifier
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.members import (
    Invitation,
    InvitationAccepted,
    InvitationCreate,
    InvitationCreated,
    InvitationPreview,
    TokenBody,
)
from devasya_api.domain.schemas import Paginated
from devasya_api.services import invitations

router = APIRouter(tags=["invitations"])
_no_store = {"Cache-Control": "no-store"}

EmailVerifierDep = Annotated[EmailVerifier, Depends(get_email_verifier)]


@router.get("/workspaces/{workspace_id}/invitations", response_model=Paginated[Invitation])
async def list_invitations(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[Invitation]:
    return await invitations.list_invitations(
        session, principal.user_id, workspace_id, limit, cursor
    )


@router.post(
    "/workspaces/{workspace_id}/invitations", response_model=InvitationCreated, status_code=201
)
async def create_invitation(
    workspace_id: UUID,
    body: InvitationCreate,
    principal: PrincipalDep,
    session: TenantSession,
    settings: SettingsDep,
    response: Response,
) -> InvitationCreated:
    response.headers.update(_no_store)
    return await invitations.create_invitation(
        session, settings, principal.user_id, workspace_id, body
    )


@router.delete("/workspaces/{workspace_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(
    workspace_id: UUID, invitation_id: UUID, principal: PrincipalDep, session: TenantSession
) -> Response:
    await invitations.revoke_invitation(session, principal.user_id, workspace_id, invitation_id)
    return Response(status_code=204)


@router.post("/invitations/preview", response_model=InvitationPreview)
async def preview_invitation(
    body: TokenBody, principal: PrincipalDep, session: TenantSession, response: Response
) -> InvitationPreview:
    response.headers.update(_no_store)
    return await invitations.preview_invitation(session, body.token)


@router.post("/invitations/accept", response_model=InvitationAccepted)
async def accept_invitation(
    body: TokenBody,
    request: Request,
    principal: PrincipalDep,
    session: TenantSession,
    verifier: EmailVerifierDep,
    response: Response,
) -> InvitationAccepted:
    response.headers.update(_no_store)
    return await invitations.accept_invitation(
        session, principal, verifier, bearer_token(request), body.token
    )
