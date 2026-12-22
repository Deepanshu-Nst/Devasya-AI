"""Schemas for MCP tokens and external MCP connections (m4-m5 contract sections 5 and 6)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

McpScope = Literal["read", "propose"]
ToolPermission = Literal["disabled", "read_only", "approval_required"]

TokenName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
# The name is embedded in tool names (``mcp:{name}:{tool}``), so it is a restricted slug.
ConnectionName = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_.-]{1,40}$")
]

# Header names a connection may never set: they would break framing or the MCP protocol itself.
_RESERVED_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "content-type",
        "transfer-encoding",
        "connection",
        "upgrade",
        "te",
        "trailer",
        "accept",
        "accept-encoding",
        "cookie",
        "set-cookie",
        "origin",
        "mcp-session-id",
        "mcp-protocol-version",
        "last-event-id",
    }
)


def _default_scopes() -> list[McpScope]:
    return ["read"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------------------- tokens
class McpTokenCreate(_Request):
    name: TokenName
    scopes: list[McpScope] = Field(default_factory=_default_scopes, min_length=1)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)

    @field_validator("scopes")
    @classmethod
    def _unique_scopes(cls, value: list[McpScope]) -> list[McpScope]:
        return sorted(set(value), key=("read", "propose").index)


class McpTokenSummary(_Response):
    id: UUID
    workspace_id: UUID
    name: str
    token_prefix: str
    scopes: list[str]
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class McpTokenCreated(BaseModel):
    """The only response that ever carries the secret."""

    token: McpTokenSummary
    secret: str


# ------------------------------------------------------------------------- connections
class McpAuthNone(_Request):
    type: Literal["none"]


class McpAuthBearer(_Request):
    type: Literal["bearer"]
    token: SecretStr = Field(min_length=1, max_length=4096)


class McpAuthHeader(_Request):
    type: Literal["header"]
    header_name: str = Field(pattern=r"^[A-Za-z0-9-]{1,64}$")
    value: SecretStr = Field(min_length=1, max_length=4096)

    @field_validator("header_name")
    @classmethod
    def _not_reserved(cls, value: str) -> str:
        if value.lower() in _RESERVED_HEADERS:
            raise ValueError("this header cannot be used for authentication")
        return value


McpAuth = Annotated[McpAuthNone | McpAuthBearer | McpAuthHeader, Field(discriminator="type")]


class McpConnectionCreate(_Request):
    name: ConnectionName
    url: str = Field(min_length=1, max_length=2048)
    auth: McpAuth = Field(default_factory=lambda: McpAuthNone(type="none"))
    enabled: bool = True


class McpConnectionUpdate(_Request):
    name: ConnectionName | None = None
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    # Present: replaces the stored credential (``none`` deletes it). Absent: unchanged.
    auth: McpAuth | None = None
    enabled: bool | None = None


class McpToolPermissionUpdate(_Request):
    permission: ToolPermission


class McpToolView(_Response):
    id: UUID
    connection_id: UUID
    name: str
    title: str | None
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    annotations: dict[str, Any]
    permission: ToolPermission
    discovered_at: datetime
    updated_at: datetime


class McpConnectionView(_Response):
    """A connection as members see it: never any credential material."""

    id: UUID
    workspace_id: UUID
    name: str
    url: str
    transport: str
    auth_type: Literal["none", "bearer", "header"]
    auth_header_name: str | None = None
    enabled: bool
    status: Literal["untested", "connected", "error", "disabled"]
    last_error_code: str | None
    last_checked_at: datetime | None
    server_info: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    tools: list[McpToolView] = Field(default_factory=list)


class McpConnectionTestResult(BaseModel):
    connection: McpConnectionView
    ok: bool
    protocol_version: str | None = None
    error_code: str | None = None
    discovered: int = 0
    changed_tools: list[str] = Field(default_factory=list)
    skipped_tools: int = 0


class McpInvocationView(_Response):
    id: UUID
    tool_name: str
    permission: str
    status: str
    error_code: str | None
    duration_ms: int | None
    user_id: UUID
    changeset_id: UUID | None
    created_at: datetime
    completed_at: datetime | None
