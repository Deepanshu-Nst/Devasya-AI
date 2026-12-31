"""MCP access token management (contract section 5): own tokens only."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Response

from devasya_api.api.dependencies import SettingsDep
from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.mcp import McpTokenCreate, McpTokenCreated, McpTokenSummary
from devasya_api.mcp import tokens

router = APIRouter(prefix="/workspaces/{workspace_id}/mcp/tokens", tags=["mcp"])


@router.get("", response_model=list[McpTokenSummary])
async def list_tokens(
    workspace_id: UUID, principal: PrincipalDep, session: TenantSession
) -> list[McpTokenSummary]:
    return await tokens.list_tokens(session, principal.user_id, workspace_id)


@router.post("", response_model=McpTokenCreated, status_code=201)
async def create_token(
    workspace_id: UUID,
    body: McpTokenCreate,
    principal: PrincipalDep,
    session: TenantSession,
    settings: SettingsDep,
    response: Response,
) -> McpTokenCreated:
    # The secret is shown exactly once: never cache this response.
    response.headers["Cache-Control"] = "no-store"
    return await tokens.create_token(session, settings, principal.user_id, workspace_id, body)


@router.delete("/{token_id}", status_code=204)
async def revoke_token(
    workspace_id: UUID, token_id: UUID, principal: PrincipalDep, session: TenantSession
) -> Response:
    await tokens.revoke_token(session, principal.user_id, workspace_id, token_id)
    return Response(status_code=204)
