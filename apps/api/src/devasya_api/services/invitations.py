"""Invitation lifecycle. Tokens, hashes, invite URLs and e-mails are never logged."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from uuid import UUID

from sqlalchemy import case, func, insert, select, text, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.auth.email_verification import EmailVerifier
from devasya_api.auth.protocols import Principal
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError, NotFoundError
from devasya_api.db.errors import mapped_db_errors
from devasya_api.db.models import WorkspaceInvitation as Inv
from devasya_api.domain.members import (
    Invitation,
    InvitationAccepted,
    InvitationCreate,
    InvitationCreated,
    InvitationPreview,
)
from devasya_api.domain.roles import Permission
from devasya_api.domain.schemas import Paginated
from devasya_api.services.access import require_permission
from devasya_api.services.pagination import decode_time_cursor, encode_cursor
from devasya_api.services.workspaces import ensure_user, get_workspace

_PREVIEW = text("SELECT * FROM app_security.preview_invitation(:h)")
_ACCEPT = text("SELECT * FROM app_security.accept_invitation(:h, :e)")

_STATUS = case(
    (Inv.revoked_at.is_not(None), "revoked"),
    (Inv.accepted_at.is_not(None), "accepted"),
    (Inv.expires_at <= func.now(), "expired"),
    else_="pending",
).label("status")
_COLUMNS = (Inv.id, Inv.email, Inv.role, _STATUS, Inv.invited_by, Inv.created_at, Inv.expires_at)


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def invitation_not_found() -> AppError:
    return AppError("Invitation not found.", code="invitation_not_found", status_code=404)


def _to_invitation(row: object) -> Invitation:
    return Invitation.model_validate(row, from_attributes=True)


async def create_invitation(
    session: AsyncSession,
    settings: Settings,
    caller: UUID,
    workspace_id: UUID,
    body: InvitationCreate,
) -> InvitationCreated:
    await require_permission(session, caller, workspace_id, Permission.MANAGE_MEMBERS)
    token = generate_token()
    with mapped_db_errors():
        # Same transaction: the previous open link for this e-mail dies as the new one is born.
        await session.execute(
            update(Inv)
            .where(
                Inv.workspace_id == workspace_id,
                Inv.email == body.email,
                Inv.accepted_at.is_(None),
                Inv.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
        )
        new_id = (
            await session.execute(
                insert(Inv)
                .values(
                    workspace_id=workspace_id,
                    email=body.email,
                    role=body.role,
                    token_hash=hash_token(token),
                    invited_by=caller,
                    expires_at=func.now() + timedelta(hours=settings.invitation_ttl_hours),
                )
                .returning(Inv.id)
            )
        ).scalar_one()
    row = (await session.execute(select(*_COLUMNS).where(Inv.id == new_id))).one()
    url = f"{settings.web_app_url.rstrip('/')}/invite#token={token}"
    return InvitationCreated(invitation=_to_invitation(row), invite_url=url)


async def list_invitations(
    session: AsyncSession, caller: UUID, workspace_id: UUID, limit: int, cursor: str | None
) -> Paginated[Invitation]:
    await require_permission(session, caller, workspace_id, Permission.MANAGE_MEMBERS)
    stmt = (
        select(*_COLUMNS)
        .where(
            Inv.workspace_id == workspace_id, Inv.accepted_at.is_(None), Inv.revoked_at.is_(None)
        )
        .order_by(Inv.created_at.desc(), Inv.id.desc())
        .limit(limit + 1)
    )
    if cursor:
        created_at, row_id = decode_time_cursor(cursor)
        stmt = stmt.where(tuple_(Inv.created_at, Inv.id) < (created_at, row_id))
    rows = (await session.execute(stmt)).all()
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        next_cursor = encode_cursor(page[-1].created_at, page[-1].id)
    return Paginated[Invitation](items=[_to_invitation(r) for r in page], next_cursor=next_cursor)


async def revoke_invitation(
    session: AsyncSession, caller: UUID, workspace_id: UUID, invitation_id: UUID
) -> None:
    """Idempotent: revoking a revoked (or already accepted) invitation changes nothing."""
    await require_permission(session, caller, workspace_id, Permission.MANAGE_MEMBERS)
    exists = (
        await session.execute(
            select(Inv.id).where(Inv.id == invitation_id, Inv.workspace_id == workspace_id)
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("Invitation not found.")
    with mapped_db_errors():
        await session.execute(
            update(Inv)
            .where(
                Inv.id == invitation_id,
                Inv.workspace_id == workspace_id,
                Inv.accepted_at.is_(None),
                Inv.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
        )


async def preview_invitation(session: AsyncSession, token: str) -> InvitationPreview:
    with mapped_db_errors():
        row = (await session.execute(_PREVIEW, {"h": hash_token(token)})).one()
    if row.status == "invalid":
        raise invitation_not_found()
    return InvitationPreview(
        workspace_id=row.workspace_id,
        workspace_name=row.workspace_name,
        role=row.role,
        expires_at=row.expires_at,
        status=row.status,
    )


async def accept_invitation(
    session: AsyncSession,
    principal: Principal,
    verifier: EmailVerifier,
    access_token: str,
    token: str,
) -> InvitationAccepted:
    # The e-mail comes only from Supabase Auth for this caller (never claims or the body).
    email = await verifier.verified_email(access_token, principal.user_id)
    await ensure_user(session, principal)  # memberships.user_id references users
    with mapped_db_errors():
        row = (await session.execute(_ACCEPT, {"h": hash_token(token), "e": email})).one()
    match row.status:
        case "accepted" | "already_accepted" | "already_member":
            pass
        case "revoked":
            raise AppError(
                "This invitation was revoked.", code="invitation_revoked", status_code=410
            )
        case "expired":
            raise AppError(
                "This invitation has expired.", code="invitation_expired", status_code=410
            )
        case "email_mismatch":
            raise AppError(
                "This invitation was sent to a different e-mail address.",
                code="invitation_email_mismatch",
                status_code=403,
            )
        case _:
            raise invitation_not_found()
    try:
        workspace = await get_workspace(session, principal.user_id, row.workspace_id)
    except NotFoundError:
        # Same user replaying a consumed link after having been removed from the workspace.
        raise invitation_not_found() from None
    status = "already_member" if row.status == "already_member" else "accepted"
    return InvitationAccepted(status=status, workspace=workspace)
