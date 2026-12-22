"""Helpers for the members/invitations integration tests (no fixtures with side effects)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import text

from devasya_api.auth.email_verification import (
    EmailNotVerifiedError,
    VerificationUnavailableError,
)
from tests.integration.conftest import Actor, Api


@dataclass
class FakeEmailVerifier:
    """Stands in for Supabase ``/auth/v1/user``: per-user confirmed e-mail (None = unconfirmed)."""

    emails: dict[UUID, str | None] = field(default_factory=dict)
    unavailable: bool = False
    calls: int = 0

    def set(self, actor: Actor, email: str | None) -> None:
        self.emails[actor.user_id] = email

    async def verified_email(self, access_token: str, user_id: UUID) -> str:
        self.calls += 1
        assert access_token  # the caller's own bearer token is always forwarded
        if self.unavailable:
            raise VerificationUnavailableError
        email = self.emails.get(user_id)
        if email is None:
            raise EmailNotVerifiedError
        return email.strip().lower()


def install_verifier(app: FastAPI) -> FakeEmailVerifier:
    verifier = FakeEmailVerifier()
    app.state.email_verifier = verifier
    return verifier


def token_from_url(invite_url: str) -> str:
    match = re.search(r"/invite#token=([A-Za-z0-9_-]+)$", invite_url)
    assert match, "unexpected invite_url shape"
    return match.group(1)


def sha256(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


async def invite(
    api: Api, owner: Actor, workspace_id: UUID | str, email: str, role: str = "editor"
) -> tuple[dict[str, Any], str]:
    r = await api.post(
        owner, f"/workspaces/{workspace_id}/invitations", {"email": email, "role": role}
    )
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body["invitation"], token_from_url(body["invite_url"])


async def insert_short_lived_invitation(
    as_user: Any, owner: Actor, workspace_id: UUID, email: str, token: str, seconds: int = 1
) -> UUID:
    """Insert as devasya_app (RLS context) an invitation that expires in ``seconds``."""
    async with as_user(owner.user_id) as s:
        row = await s.execute(
            text(
                "INSERT INTO workspace_invitations "
                "(workspace_id, email, role, token_hash, invited_by, expires_at) "
                "VALUES (:w, :e, 'viewer', :h, :u, clock_timestamp() + make_interval(secs => :s)) "
                "RETURNING id"
            ),
            {"w": workspace_id, "e": email, "h": sha256(token), "u": owner.user_id, "s": seconds},
        )
        return UUID(str(row.scalar_one()))
