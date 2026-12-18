"""Auth interfaces."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel


class Principal(BaseModel):
    """Authenticated caller."""

    user_id: UUID
    workspace_ids: frozenset[UUID]


class AuthVerifier(Protocol):
    """Verifies a Supabase JWT and returns the caller."""

    async def verify(self, token: str) -> Principal: ...
