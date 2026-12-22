"""External MCP server connections (contract section 6). Owners manage; members read."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from devasya_api.api.dependencies import SettingsDep
from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.mcp import (
    McpConnectionCreate,
    McpConnectionTestResult,
    McpConnectionUpdate,
    McpConnectionView,
    McpInvocationView,
    McpToolPermissionUpdate,
    McpToolView,
)
from devasya_api.mcp import connections
from devasya_api.mcp.ssrf import Resolver

router = APIRouter(prefix="/workspaces/{workspace_id}/mcp/connections", tags=["mcp"])
_NO_STORE = {"Cache-Control": "no-store"}


def _resolver(request: Request) -> Resolver | None:
    """Test seam: ``app.state.mcp_resolver`` replaces DNS in tests; ``None`` = system DNS."""
    resolver: Resolver | None = getattr(request.app.state, "mcp_resolver", None)
    return resolver


@router.get("", response_model=list[McpConnectionView])
async def list_connections(
    workspace_id: UUID, principal: PrincipalDep, session: TenantSession
) -> list[McpConnectionView]:
    return await connections.list_connections(session, principal.user_id, workspace_id)


@router.post("", response_model=McpConnectionView, status_code=201)
async def create_connection(
    workspace_id: UUID,
    body: McpConnectionCreate,
    request: Request,
    principal: PrincipalDep,
    session: TenantSession,
    settings: SettingsDep,
    response: Response,
) -> McpConnectionView:
    response.headers.update(_NO_STORE)
    return await connections.create_connection(
        session, settings, principal.user_id, workspace_id, body, _resolver(request)
    )


@router.get("/{connection_id}", response_model=McpConnectionView)
async def get_connection(
    workspace_id: UUID, connection_id: UUID, principal: PrincipalDep, session: TenantSession
) -> McpConnectionView:
    return await connections.get_connection(session, principal.user_id, workspace_id, connection_id)


@router.patch("/{connection_id}", response_model=McpConnectionView)
async def update_connection(
    workspace_id: UUID,
    connection_id: UUID,
    body: McpConnectionUpdate,
    request: Request,
    principal: PrincipalDep,
    session: TenantSession,
    settings: SettingsDep,
    response: Response,
) -> McpConnectionView:
    response.headers.update(_NO_STORE)
    return await connections.update_connection(
        session, settings, principal.user_id, workspace_id, connection_id, body, _resolver(request)
    )


@router.delete("/{connection_id}", status_code=204)
async def delete_connection(
    workspace_id: UUID, connection_id: UUID, principal: PrincipalDep, session: TenantSession
) -> Response:
    await connections.delete_connection(session, principal.user_id, workspace_id, connection_id)
    return Response(status_code=204)


@router.post("/{connection_id}/test", response_model=McpConnectionTestResult)
async def test_connection(
    workspace_id: UUID,
    connection_id: UUID,
    request: Request,
    principal: PrincipalDep,
    settings: SettingsDep,
) -> McpConnectionTestResult:
    # No request-wide DB transaction: the network is used between two short ones.
    return await connections.check_connection(
        request.app.state.session_factory,
        settings,
        principal.user_id,
        workspace_id,
        connection_id,
        _resolver(request),
    )


@router.patch("/{connection_id}/tools/{tool_id}", response_model=McpToolView)
async def update_tool(
    workspace_id: UUID,
    connection_id: UUID,
    tool_id: UUID,
    body: McpToolPermissionUpdate,
    principal: PrincipalDep,
    session: TenantSession,
) -> McpToolView:
    return await connections.set_tool_permission(
        session, principal.user_id, workspace_id, connection_id, tool_id, body.permission
    )


@router.get("/{connection_id}/invocations", response_model=list[McpInvocationView])
async def list_invocations(
    workspace_id: UUID,
    connection_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[McpInvocationView]:
    return await connections.list_invocations(
        session, principal.user_id, workspace_id, connection_id, limit
    )
