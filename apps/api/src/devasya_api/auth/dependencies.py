"""FastAPI auth dependency. Fails closed until real verification exists (M2)."""

from __future__ import annotations

from devasya_api.auth.protocols import Principal
from devasya_api.core.errors import AppError


class AuthNotConfiguredError(AppError):
    code = "auth_not_configured"
    status_code = 401


async def require_principal() -> Principal:
    """Always rejects. Not used by any route in M1."""
    raise AuthNotConfiguredError("Authentication is not configured.")
