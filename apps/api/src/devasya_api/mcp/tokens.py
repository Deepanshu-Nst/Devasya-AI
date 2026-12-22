"""Personal MCP access tokens (contract section 5).

A token is ``dvs_mcp_`` plus 40 random alphanumerics. Only ``sha256(token)`` is stored (the
API role cannot even read that column back); the display prefix is the first 12 characters.
Resolution at request time is ``app_security.resolve_mcp_token`` (SECURITY DEFINER).
"""

from __future__ import annotations

import hashlib
import secrets
import string
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError, NotFoundError
from devasya_api.db.models import McpAccessToken
from devasya_api.domain.mcp import McpTokenCreate, McpTokenCreated, McpTokenSummary
from devasya_api.domain.roles import Permission, Role
from devasya_api.services.access import require_permission

TOKEN_PREFIX = "dvs_mcp_"  # noqa: S105 - a public format marker, not a secret
_ALPHABET = string.ascii_letters + string.digits
_RANDOM_LENGTH = 40
MAX_ACTIVE_TOKENS_PER_USER = 25


def generate_token() -> str:
    return TOKEN_PREFIX + "".join(secrets.choice(_ALPHABET) for _ in range(_RANDOM_LENGTH))


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def looks_like_token(value: str) -> bool:
    return (
        value.startswith(TOKEN_PREFIX)
        and len(value) == len(TOKEN_PREFIX) + _RANDOM_LENGTH
        and value.isascii()
        and value[len(TOKEN_PREFIX) :].isalnum()
    )


@dataclass(frozen=True, slots=True)
class ResolvedToken:
    token_id: UUID
    user_id: UUID
    workspace_id: UUID
    scopes: frozenset[str]
    role: Role


async def resolve_token(session: AsyncSession, token: str) -> ResolvedToken | None:
    """Look up a token through the SECURITY DEFINER function; ``None`` for any failure.

    Unknown, revoked, expired and no-longer-member are indistinguishable by design.
    """
    if not looks_like_token(token):
        return None
    row = (
        await session.execute(
            text(
                "SELECT token_id, user_id, workspace_id, scopes, role "
                "FROM app_security.resolve_mcp_token(:h)"
            ),
            {"h": hash_token(token)},
        )
    ).first()
    if row is None:
        return None
    return ResolvedToken(
        token_id=row.token_id,
        user_id=row.user_id,
        workspace_id=row.workspace_id,
        scopes=frozenset(row.scopes),
        role=Role(row.role),
    )


_COLUMNS = (
    McpAccessToken.id,
    McpAccessToken.workspace_id,
    McpAccessToken.name,
    McpAccessToken.token_prefix,
    McpAccessToken.scopes,
    McpAccessToken.expires_at,
    McpAccessToken.last_used_at,
    McpAccessToken.revoked_at,
    McpAccessToken.created_at,
)


class TooManyTokensError(AppError):
    code = "too_many_tokens"
    status_code = 409

    def __init__(self) -> None:
        super().__init__("Revoke an unused token before creating another one.")


async def create_token(
    session: AsyncSession,
    settings: Settings,
    user_id: UUID,
    workspace_id: UUID,
    body: McpTokenCreate,
) -> McpTokenCreated:
    role = await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    if "propose" in body.scopes and role is Role.VIEWER:
        # A viewer's changeset proposals would always be refused: do not mint a token for it.
        raise AppError(
            "Viewers can only create read-scoped tokens.", code="forbidden", status_code=403
        )
    active = (
        await session.execute(
            select(func.count())
            .select_from(McpAccessToken)
            .where(
                McpAccessToken.workspace_id == workspace_id,
                McpAccessToken.user_id == user_id,
                McpAccessToken.revoked_at.is_(None),
                (McpAccessToken.expires_at.is_(None)) | (McpAccessToken.expires_at > func.now()),
            )
        )
    ).scalar_one()
    if active >= MAX_ACTIVE_TOKENS_PER_USER:
        raise TooManyTokensError
    secret = generate_token()
    days = body.expires_in_days or settings.mcp_token_ttl_days
    expires_at = datetime.now(UTC) + timedelta(days=days)
    token_id = (
        await session.execute(
            text(
                "INSERT INTO mcp_access_tokens "
                "(workspace_id, user_id, name, token_hash, token_prefix, scopes, expires_at) "
                "VALUES (:w, :u, :n, :h, :p, :s, :e) RETURNING id"
            ),
            {
                "w": workspace_id,
                "u": user_id,
                "n": body.name,
                "h": hash_token(secret),
                "p": secret[:12],
                "s": list(body.scopes),
                "e": expires_at,
            },
        )
    ).scalar_one()
    row = (await session.execute(select(*_COLUMNS).where(McpAccessToken.id == token_id))).one()
    return McpTokenCreated(token=McpTokenSummary.model_validate(row), secret=secret)


async def list_tokens(
    session: AsyncSession, user_id: UUID, workspace_id: UUID
) -> list[McpTokenSummary]:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    rows = (
        await session.execute(
            select(*_COLUMNS)
            .where(McpAccessToken.workspace_id == workspace_id, McpAccessToken.user_id == user_id)
            .order_by(McpAccessToken.created_at.desc(), McpAccessToken.id)
            .limit(200)
        )
    ).all()
    return [McpTokenSummary.model_validate(r) for r in rows]


async def revoke_token(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, token_id: UUID
) -> None:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    owned = (
        await session.execute(
            select(McpAccessToken.id).where(
                McpAccessToken.id == token_id,
                McpAccessToken.workspace_id == workspace_id,
                McpAccessToken.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if owned is None:
        raise NotFoundError("Token not found.")
    await session.execute(
        update(McpAccessToken)
        .where(McpAccessToken.id == token_id, McpAccessToken.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )
