"""M4 MCP access tokens and external MCP connections (migration 0006). Query-only mappings.

``devasya_app`` can never read ``mcp_access_tokens.token_hash``; select explicit columns.
``mcp_connection_secrets.ciphertext`` is only ever decrypted in memory, never returned.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, LargeBinary, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base

_TS = DateTime(timezone=True)


class McpAccessToken(Base):
    __tablename__ = "mcp_access_tokens"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    name: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary)
    token_prefix: Mapped[str] = mapped_column(Text)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text))
    expires_at: Mapped[datetime | None] = mapped_column(_TS)
    last_used_at: Mapped[datetime | None] = mapped_column(_TS)
    revoked_at: Mapped[datetime | None] = mapped_column(_TS)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class McpConnection(Base):
    __tablename__ = "mcp_connections"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    created_by: Mapped[UUID] = mapped_column()
    name: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    transport: Mapped[str] = mapped_column(Text, server_default=text("'streamable_http'"))
    auth_type: Mapped[str] = mapped_column(Text, server_default=text("'none'"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'untested'"))
    last_error_code: Mapped[str | None] = mapped_column(Text)
    last_checked_at: Mapped[datetime | None] = mapped_column(_TS)
    server_info: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class McpConnectionSecret(Base):
    __tablename__ = "mcp_connection_secrets"

    connection_id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column()
    header_name: Mapped[str | None] = mapped_column(Text)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class McpTool(Base):
    __tablename__ = "mcp_tools"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    connection_id: Mapped[UUID] = mapped_column()
    workspace_id: Mapped[UUID] = mapped_column()
    name: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, server_default=text("''"))
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    output_schema: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    annotations: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    schema_hash: Mapped[bytes] = mapped_column(LargeBinary)
    permission: Mapped[str] = mapped_column(Text, server_default=text("'disabled'"))
    discovered_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
