"""Authentication errors (401 with ``WWW-Authenticate: Bearer``, or 503 on key outage)."""

from __future__ import annotations

from devasya_api.core.errors import AppError, UnauthorizedError


class AuthNotConfiguredError(UnauthorizedError):
    code = "auth_not_configured"

    def __init__(self) -> None:
        super().__init__("Authentication is not configured.", code="auth_not_configured")


class InvalidTokenError(UnauthorizedError):
    def __init__(self) -> None:
        super().__init__("The access token is invalid.", code="invalid_token")


class TokenExpiredError(UnauthorizedError):
    def __init__(self) -> None:
        super().__init__("The access token has expired.", code="token_expired")


class JwksUnavailableError(AppError):
    """Signing keys could not be obtained. Fails closed: the token is not accepted."""

    code = "auth_unavailable"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("Authentication is temporarily unavailable.", headers={"Retry-After": "5"})
