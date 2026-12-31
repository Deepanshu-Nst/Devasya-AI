"""Members and invitations schemas (m3-integration-contract.md section 3)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from devasya_api.domain.roles import Role
from devasya_api.domain.schemas import WorkspaceSummary

MAX_EMAIL_LENGTH = 320
_EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+$")

InvitationStatus = Literal["pending", "expired", "accepted", "revoked"]
AssignableRole = Literal["editor", "viewer"]


def normalize_email(value: str) -> str:
    """Strip and lower-case an address; reject anything that is not ``local@domain``."""
    email = value.strip().lower()
    if not 3 <= len(email) <= MAX_EMAIL_LENGTH or not _EMAIL_SHAPE.match(email):
        raise ValueError("invalid e-mail address")
    return email


# ``max_length`` is applied before normalisation so oversized input is cheap to reject.
EmailAddress = Annotated[
    str, StringConstraints(max_length=2 * MAX_EMAIL_LENGTH), AfterValidator(normalize_email)
]
TokenString = Annotated[str, StringConstraints(min_length=1, max_length=512)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Member(BaseModel):
    user_id: UUID
    display_name: str | None
    avatar_url: str | None
    email: str | None
    role: Role
    joined_at: datetime
    is_current_user: bool


class MemberRoleUpdate(_Request):
    role: AssignableRole


class Invitation(BaseModel):
    id: UUID
    email: str
    role: AssignableRole
    status: InvitationStatus
    invited_by: UUID
    created_at: datetime
    expires_at: datetime


class InvitationCreate(_Request):
    email: EmailAddress
    role: AssignableRole


class InvitationCreated(BaseModel):
    invitation: Invitation
    invite_url: str


class TokenBody(_Request):
    token: TokenString


class InvitationPreview(BaseModel):
    workspace_id: UUID
    workspace_name: str
    role: AssignableRole
    expires_at: datetime
    status: InvitationStatus


class InvitationAccepted(BaseModel):
    status: Literal["accepted", "already_member"]
    workspace: WorkspaceSummary
