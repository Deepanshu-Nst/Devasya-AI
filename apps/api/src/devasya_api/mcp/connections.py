"""External MCP connections: owner CRUD, test/discovery, tool permissions, history.

All reads and writes run as the caller under RLS (members read, owners manage). Credentials
are encrypted before they reach the database (``crypto``) and are never part of any response,
log line or audit row. Network access always goes through ``ssrf`` and ``client``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, null, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql import func

from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError, ConflictError, NotFoundError
from devasya_api.db.models import (
    McpConnection,
    McpConnectionSecret,
    McpTool,
    ToolInvocation,
)
from devasya_api.db.rls import set_request_context
from devasya_api.domain.mcp import (
    McpAuthBearer,
    McpAuthHeader,
    McpConnectionCreate,
    McpConnectionTestResult,
    McpConnectionUpdate,
    McpConnectionView,
    McpInvocationView,
    McpToolView,
    ToolPermission,
)
from devasya_api.domain.roles import Permission
from devasya_api.mcp.client import (
    DiscoveryResult,
    McpClientError,
    build_headers,
    discover_tools,
)
from devasya_api.mcp.crypto import (
    CredentialCipher,
    CredentialDecryptionError,
    EncryptionNotConfiguredError,
    build_cipher,
)
from devasya_api.mcp.ssrf import Resolver, UrlNotAllowedError, resolve_and_check
from devasya_api.services.access import require_permission

logger = logging.getLogger("devasya_api.mcp.client")

# "Owners only" reuses the permission that only owners hold.
_OWNER_ONLY = Permission.MANAGE_MEMBERS
_MEMBER = Permission.READ_WORKSPACE


class EncryptionUnavailableError(AppError):
    code = "encryption_not_configured"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("Credential encryption is not configured on this server.")


class UrlRejectedError(AppError):
    code = "url_not_allowed"
    status_code = 422

    def __init__(self, reason: str) -> None:
        super().__init__(f"This server address is not allowed ({reason}).")


def _cipher(settings: Settings) -> CredentialCipher:
    try:
        return build_cipher(settings)
    except EncryptionNotConfiguredError:
        raise EncryptionUnavailableError from None


def _tool_view(tool: McpTool) -> McpToolView:
    return McpToolView.model_validate(tool)


def _view(
    connection: McpConnection,
    tools: Sequence[McpTool],
    header_name: str | None,
) -> McpConnectionView:
    return McpConnectionView(
        id=connection.id,
        workspace_id=connection.workspace_id,
        name=connection.name,
        url=connection.url,
        transport=connection.transport,
        auth_type=connection.auth_type,
        auth_header_name=header_name,
        enabled=connection.enabled,
        status=connection.status,
        last_error_code=connection.last_error_code,
        last_checked_at=connection.last_checked_at,
        server_info=connection.server_info,
        created_at=connection.created_at,
        updated_at=connection.updated_at,
        tools=[_tool_view(t) for t in tools],
    )


async def _header_names(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, str | None]:
    if not ids:
        return {}
    rows = await session.execute(
        select(McpConnectionSecret.connection_id, McpConnectionSecret.header_name).where(
            McpConnectionSecret.connection_id.in_(ids)
        )
    )
    return {r.connection_id: r.header_name for r in rows}


async def _tools_for(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, list[McpTool]]:
    grouped: dict[UUID, list[McpTool]] = {i: [] for i in ids}
    if not ids:
        return grouped
    rows = (
        (
            await session.execute(
                select(McpTool).where(McpTool.connection_id.in_(ids)).order_by(McpTool.name)
            )
        )
        .scalars()
        .all()
    )
    for tool in rows:
        grouped[tool.connection_id].append(tool)
    return grouped


async def list_connections(
    session: AsyncSession, user_id: UUID, workspace_id: UUID
) -> list[McpConnectionView]:
    await require_permission(session, user_id, workspace_id, _MEMBER)
    rows = (
        (
            await session.execute(
                select(McpConnection)
                .where(McpConnection.workspace_id == workspace_id)
                .order_by(McpConnection.name)
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    ids = [r.id for r in rows]
    tools = await _tools_for(session, ids)
    names = await _header_names(session, ids)
    return [_view(r, tools[r.id], names.get(r.id)) for r in rows]


async def _load(session: AsyncSession, workspace_id: UUID, connection_id: UUID) -> McpConnection:
    row = (
        await session.execute(
            select(McpConnection).where(
                McpConnection.id == connection_id, McpConnection.workspace_id == workspace_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("MCP connection not found.")
    return row


async def get_connection(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, connection_id: UUID
) -> McpConnectionView:
    await require_permission(session, user_id, workspace_id, _MEMBER)
    row = await _load(session, workspace_id, connection_id)
    tools = await _tools_for(session, [row.id])
    names = await _header_names(session, [row.id])
    return _view(row, tools[row.id], names.get(row.id))


async def _checked_url(url: str, settings: Settings, resolver: Resolver | None) -> str:
    try:
        target = await resolve_and_check(url, settings, resolver)
    except UrlNotAllowedError as exc:
        raise UrlRejectedError(exc.reason) from None
    return target.url


async def _store_secret(
    session: AsyncSession,
    settings: Settings,
    workspace_id: UUID,
    connection_id: UUID,
    auth: McpAuthBearer | McpAuthHeader,
) -> None:
    cipher = _cipher(settings)
    if isinstance(auth, McpAuthBearer):
        header_name: str | None = None
        ciphertext, key_id = cipher.encrypt(auth.token.get_secret_value())
    else:
        header_name = auth.header_name
        ciphertext, key_id = cipher.encrypt(auth.value.get_secret_value())
    existing = (
        await session.execute(
            select(McpConnectionSecret.connection_id).where(
                McpConnectionSecret.connection_id == connection_id
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        await session.execute(
            insert(McpConnectionSecret).values(
                connection_id=connection_id,
                workspace_id=workspace_id,
                header_name=header_name,
                ciphertext=ciphertext,
                key_id=key_id,
            )
        )
    else:
        await session.execute(
            update(McpConnectionSecret)
            .where(McpConnectionSecret.connection_id == connection_id)
            .values(header_name=header_name, ciphertext=ciphertext, key_id=key_id)
        )


async def create_connection(
    session: AsyncSession,
    settings: Settings,
    user_id: UUID,
    workspace_id: UUID,
    body: McpConnectionCreate,
    resolver: Resolver | None = None,
) -> McpConnectionView:
    await require_permission(session, user_id, workspace_id, _OWNER_ONLY)
    if body.auth.type != "none":
        _cipher(settings)  # fail before anything is written
    url = await _checked_url(body.url, settings, resolver)
    try:
        async with session.begin_nested():
            connection_id = (
                await session.execute(
                    insert(McpConnection)
                    .values(
                        workspace_id=workspace_id,
                        created_by=user_id,
                        name=body.name,
                        url=url,
                        transport="streamable_http",
                        auth_type=body.auth.type,
                        enabled=body.enabled,
                    )
                    .returning(McpConnection.id)
                )
            ).scalar_one()
    except IntegrityError:
        raise ConflictError(
            "A connection with this name already exists.", code="name_taken"
        ) from None
    if isinstance(body.auth, McpAuthBearer | McpAuthHeader):
        await _store_secret(session, settings, workspace_id, connection_id, body.auth)
    if not body.enabled:
        await session.execute(
            update(McpConnection).where(McpConnection.id == connection_id).values(status="disabled")
        )
    return await get_connection(session, user_id, workspace_id, connection_id)


async def update_connection(
    session: AsyncSession,
    settings: Settings,
    user_id: UUID,
    workspace_id: UUID,
    connection_id: UUID,
    body: McpConnectionUpdate,
    resolver: Resolver | None = None,
) -> McpConnectionView:
    await require_permission(session, user_id, workspace_id, _OWNER_ONLY)
    row = await _load(session, workspace_id, connection_id)
    values: dict[str, Any] = {}
    if body.name is not None and body.name != row.name:
        values["name"] = body.name
    if body.url is not None:
        url = await _checked_url(body.url, settings, resolver)
        if url != row.url:
            values.update(url=url, status="untested", last_error_code=None, server_info={})
            # Permissions never carry over to a different server.
            await session.execute(delete(McpTool).where(McpTool.connection_id == row.id))
    if body.auth is not None:
        if body.auth.type == "none":
            await session.execute(
                delete(McpConnectionSecret).where(McpConnectionSecret.connection_id == row.id)
            )
        else:
            await _store_secret(session, settings, workspace_id, row.id, body.auth)
        values["auth_type"] = body.auth.type
        values.setdefault("status", "untested")
    if body.enabled is not None and body.enabled != row.enabled:
        values["enabled"] = body.enabled
        values["status"] = "untested" if body.enabled else "disabled"
    if values:
        try:
            async with session.begin_nested():
                await session.execute(
                    update(McpConnection).where(McpConnection.id == row.id).values(**values)
                )
        except IntegrityError:
            raise ConflictError(
                "A connection with this name already exists.", code="name_taken"
            ) from None
    session.expire_all()
    return await get_connection(session, user_id, workspace_id, connection_id)


async def delete_connection(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, connection_id: UUID
) -> None:
    await require_permission(session, user_id, workspace_id, _OWNER_ONLY)
    row = await _load(session, workspace_id, connection_id)
    await session.execute(delete(McpConnection).where(McpConnection.id == row.id))


async def set_tool_permission(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    connection_id: UUID,
    tool_id: UUID,
    permission: ToolPermission,
) -> McpToolView:
    await require_permission(session, user_id, workspace_id, _OWNER_ONLY)
    tool = (
        await session.execute(
            select(McpTool).where(
                McpTool.id == tool_id,
                McpTool.connection_id == connection_id,
                McpTool.workspace_id == workspace_id,
            )
        )
    ).scalar_one_or_none()
    if tool is None:
        raise NotFoundError("MCP tool not found.")
    pk = tool.id
    await session.execute(update(McpTool).where(McpTool.id == pk).values(permission=permission))
    session.expire_all()
    refreshed = (await session.execute(select(McpTool).where(McpTool.id == pk))).scalar_one()
    logger.info(
        "mcp tool permission changed",
        extra={
            "connection_id": str(connection_id),
            "tool_id": str(tool_id),
            "permission": permission,
        },
    )
    return _tool_view(refreshed)


async def list_invocations(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    connection_id: UUID,
    limit: int = 50,
) -> list[McpInvocationView]:
    await require_permission(session, user_id, workspace_id, _MEMBER)
    await _load(session, workspace_id, connection_id)
    rows = (
        (
            await session.execute(
                select(ToolInvocation)
                .where(
                    ToolInvocation.workspace_id == workspace_id,
                    ToolInvocation.mcp_connection_id == connection_id,
                )
                .order_by(ToolInvocation.created_at.desc(), ToolInvocation.id)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [McpInvocationView.model_validate(r) for r in rows]


# ---------------------------------------------------------------------------- test / discovery
async def check_connection(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    user_id: UUID,
    workspace_id: UUID,
    connection_id: UUID,
    resolver: Resolver | None = None,
) -> McpConnectionTestResult:
    """Connect, initialize, list tools and store them (new tools are ``disabled``).

    The database transaction is closed while the network is used; results are written in a
    second transaction. A failure is recorded on the connection (status ``error`` + code).
    """
    started = time.perf_counter()
    async with session_factory() as session, session.begin():
        await set_request_context(session, user_id)
        await require_permission(session, user_id, workspace_id, _OWNER_ONLY)
        row = await _load(session, workspace_id, connection_id)
        secret = (
            await session.execute(
                select(McpConnectionSecret).where(McpConnectionSecret.connection_id == row.id)
            )
        ).scalar_one_or_none()
        url, auth_type = row.url, row.auth_type
        header_name = secret.header_name if secret else None
        ciphertext = bytes(secret.ciphertext) if secret else None

    result: DiscoveryResult | None = None
    error_code: str | None = None
    try:
        headers = _headers_for(settings, auth_type, header_name, ciphertext)
        try:
            target = await resolve_and_check(url, settings, resolver)
        except UrlNotAllowedError:
            raise McpClientError("url_not_allowed") from None
        result = await discover_tools(target, headers, settings)
    except McpClientError as exc:
        error_code = exc.code

    async with session_factory() as session, session.begin():
        await set_request_context(session, user_id)
        # The owner check is repeated: the role may have changed while we were connected.
        await require_permission(session, user_id, workspace_id, _OWNER_ONLY)
        changed: list[str] = []
        if result is not None:
            changed = await _store_discovery(session, workspace_id, connection_id, result)
            values: dict[str, Any] = {
                "status": "connected",
                "last_error_code": None,
                "last_checked_at": func.now(),
                "server_info": {
                    "name": result.server_name,
                    "version": result.server_version,
                    "protocol_version": result.protocol_version,
                    "tool_count": len(result.tools),
                },
            }
        else:
            values = {
                "status": "error",
                "last_error_code": error_code,
                "last_checked_at": func.now(),
            }
        await session.execute(
            update(McpConnection)
            .where(McpConnection.id == connection_id, McpConnection.workspace_id == workspace_id)
            .values(**values)
        )
        view = await get_connection(session, user_id, workspace_id, connection_id)
    logger.info(
        "mcp connection tested",
        extra={
            "connection_id": str(connection_id),
            "workspace_id": str(workspace_id),
            "ok": result is not None,
            "error_code": error_code,
            "tools": len(result.tools) if result else 0,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        },
    )
    return McpConnectionTestResult(
        connection=view,
        ok=result is not None,
        protocol_version=result.protocol_version if result else None,
        error_code=error_code,
        discovered=len(result.tools) if result else 0,
        changed_tools=changed,
        skipped_tools=result.skipped if result else 0,
    )


def _headers_for(
    settings: Settings, auth_type: str, header_name: str | None, ciphertext: bytes | None
) -> dict[str, str]:
    if auth_type == "none":
        return {}
    if ciphertext is None:
        raise McpClientError("credentials_missing")
    try:
        plaintext = build_cipher(settings).decrypt(ciphertext)
    except EncryptionNotConfiguredError:
        raise McpClientError("encryption_not_configured") from None
    except CredentialDecryptionError:
        raise McpClientError("credentials_unreadable") from None
    return build_headers(auth_type, header_name, plaintext)


async def _store_discovery(
    session: AsyncSession, workspace_id: UUID, connection_id: UUID, result: DiscoveryResult
) -> list[str]:
    """Upsert discovered tools. New tools and tools whose schema hash changed are ``disabled``."""
    existing = {
        t.name: t
        for t in (
            await session.execute(select(McpTool).where(McpTool.connection_id == connection_id))
        )
        .scalars()
        .all()
    }
    changed: list[str] = []
    now: datetime | Any = func.now()
    for tool in result.tools:
        previous = existing.get(tool.name)
        fields: dict[str, Any] = {
            "title": tool.title,
            "description": tool.description,
            "input_schema": tool.input_schema,
            "output_schema": tool.output_schema if tool.output_schema is not None else null(),
            "annotations": tool.annotations,
            "schema_hash": tool.schema_hash,
        }
        if previous is None:
            await session.execute(
                insert(McpTool).values(
                    connection_id=connection_id,
                    workspace_id=workspace_id,
                    name=tool.name,
                    permission="disabled",
                    **fields,
                )
            )
        elif bytes(previous.schema_hash) != tool.schema_hash:
            changed.append(tool.name)
            await session.execute(
                update(McpTool)
                .where(McpTool.id == previous.id)
                .values(permission="disabled", discovered_at=now, **fields)
            )
        else:
            await session.execute(
                update(McpTool).where(McpTool.id == previous.id).values(discovered_at=now)
            )
    current = {t.name for t in result.tools}
    gone = [name for name in existing if name not in current]
    if gone:
        await session.execute(
            delete(McpTool).where(McpTool.connection_id == connection_id, McpTool.name.in_(gone))
        )
    return changed
