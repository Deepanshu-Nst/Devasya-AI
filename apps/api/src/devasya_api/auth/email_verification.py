"""Verified e-mail lookup via Supabase Auth (``GET {SUPABASE_URL}/auth/v1/user``).

The caller's own bearer token is forwarded together with the publishable key. The result is
the only source of the e-mail used for invitation acceptance: never JWT claims, never a
request body. Tokens and e-mail addresses are never logged here.
"""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

import httpx
from fastapi import Request

from devasya_api.auth.errors import InvalidTokenError
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError


class EmailNotVerifiedError(AppError):
    code = "email_not_verified"
    status_code = 403

    def __init__(self) -> None:
        super().__init__("Your e-mail address is not verified.")


class VerificationUnavailableError(AppError):
    code = "auth_unavailable"
    status_code = 503

    def __init__(self) -> None:
        super().__init__(
            "E-mail verification is temporarily unavailable.", headers={"Retry-After": "5"}
        )


class EmailVerifier(Protocol):
    async def verified_email(self, access_token: str, user_id: UUID) -> str:
        """Return the caller's confirmed, lower-cased e-mail or raise an AppError."""
        ...


class SupabaseEmailVerifier:
    def __init__(
        self,
        *,
        supabase_url: str | None,
        publishable_key: str | None,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = f"{supabase_url.rstrip('/')}/auth/v1/user" if supabase_url else None
        self._key = publishable_key or None
        self._timeout = timeout_seconds
        self._transport = transport

    @classmethod
    def from_settings(
        cls, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> SupabaseEmailVerifier:
        return cls(
            supabase_url=settings.supabase_url,
            publishable_key=settings.supabase_publishable_key,
            timeout_seconds=settings.auth_user_fetch_timeout_seconds,
            transport=transport,
        )

    async def verified_email(self, access_token: str, user_id: UUID) -> str:
        if self._url is None or self._key is None:
            raise VerificationUnavailableError
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport, follow_redirects=False
            ) as client:
                response = await client.get(
                    self._url,
                    headers={"Authorization": f"Bearer {access_token}", "apikey": self._key},
                )
        except httpx.HTTPError as exc:
            raise VerificationUnavailableError from exc
        if response.status_code == 401:
            raise InvalidTokenError
        if response.status_code != 200:
            raise VerificationUnavailableError
        try:
            data: Any = response.json()
        except ValueError as exc:
            raise VerificationUnavailableError from exc
        return _confirmed_email(data, user_id)


def _confirmed_email(data: Any, user_id: UUID) -> str:
    if not isinstance(data, dict):
        raise VerificationUnavailableError
    try:
        same_user = UUID(str(data.get("id"))) == user_id
    except ValueError:
        same_user = False
    email = data.get("email")
    if (
        not same_user
        or data.get("email_confirmed_at") is None
        or not isinstance(email, str)
        or not email.strip()
    ):
        raise EmailNotVerifiedError
    return email.strip().lower()


def bearer_token(request: Request) -> str:
    """The already-verified bearer token of this request."""
    return request.headers.get("authorization", "").partition(" ")[2].strip()


def get_email_verifier(request: Request) -> EmailVerifier:
    """App-state override (tests) or a verifier built from settings."""
    state = request.app.state
    verifier: EmailVerifier | None = getattr(state, "email_verifier", None)
    if verifier is None:
        verifier = SupabaseEmailVerifier.from_settings(state.settings)
    return verifier
