"""Auth interfaces and the verified caller."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class Principal(BaseModel):
    """Authenticated caller, built only from a verified token.

    Profile fields are display data; they are never used for authorisation. Workspace
    membership is not part of the principal: it is checked per request in the database.
    """

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    email: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None
    session_id: str | None = None
    # Verified claims needed later (iss, aud, exp, iat, role, aal). Never logged.
    claims: Mapping[str, Any] = {}


class AuthVerifier(Protocol):
    """Verifies a Supabase JWT and returns the caller."""

    async def verify(self, token: str) -> Principal: ...
