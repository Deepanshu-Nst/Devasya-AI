"""Current user: bootstrap and profile."""

from __future__ import annotations

from fastapi import APIRouter

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.schemas import MeResponse
from devasya_api.services import workspaces

router = APIRouter(prefix="/me", tags=["me"])


@router.post("/bootstrap", response_model=MeResponse)
async def bootstrap(principal: PrincipalDep, session: TenantSession) -> MeResponse:
    """Upsert the user from verified claims and ensure one personal workspace."""
    return await workspaces.bootstrap(session, principal)


@router.get("", response_model=MeResponse)
async def me(principal: PrincipalDep, session: TenantSession) -> MeResponse:
    return await workspaces.get_me(session, principal)
