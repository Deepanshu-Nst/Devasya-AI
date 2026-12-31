"""Single-use WebSocket tickets: 32 random bytes, only the SHA-256 is stored in Redis."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from redis.exceptions import RedisError

PREFIX = "devasya:voice:ticket:"


@dataclass(frozen=True, slots=True)
class TicketClaims:
    user_id: UUID
    workspace_id: UUID
    session_id: UUID
    token_exp: float | None = None  # JWT exp (epoch seconds) of the creating request


class TicketStoreUnavailableError(Exception):
    pass


def hash_ticket(ticket: str) -> str:
    return hashlib.sha256(ticket.encode()).hexdigest()


class TicketStore:
    def __init__(self, redis: Any, ttl_seconds: int) -> None:
        self._redis = redis
        self._ttl = ttl_seconds

    async def issue(self, claims: TicketClaims) -> str:
        ticket = secrets.token_urlsafe(32)
        payload = json.dumps(
            {
                "u": str(claims.user_id),
                "w": str(claims.workspace_id),
                "s": str(claims.session_id),
                "x": claims.token_exp,
            }
        )
        try:
            await self._redis.set(PREFIX + hash_ticket(ticket), payload, ex=self._ttl)
        except (RedisError, OSError, TimeoutError):
            raise TicketStoreUnavailableError from None
        return ticket

    async def redeem(self, ticket: str) -> TicketClaims | None:
        """Atomically consume the ticket (GETDEL): a second redemption returns ``None``."""
        if not ticket or len(ticket) > 128:
            return None
        try:
            raw = await self._redis.getdel(PREFIX + hash_ticket(ticket))
        except (RedisError, OSError, TimeoutError):
            raise TicketStoreUnavailableError from None
        if raw is None:
            return None
        try:
            data = json.loads(raw)
            return TicketClaims(UUID(data["u"]), UUID(data["w"]), UUID(data["s"]), data.get("x"))
        except (ValueError, KeyError, TypeError):
            return None
