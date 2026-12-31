"""FastAPI auth dependency and verifier construction."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from devasya_api.auth.errors import AuthNotConfiguredError, InvalidTokenError
from devasya_api.auth.jwks import JwksCache, JwksFetcher, make_http_fetcher
from devasya_api.auth.protocols import AuthVerifier, Principal
from devasya_api.auth.verifier import SupabaseJwtVerifier
from devasya_api.core.config import Settings
from devasya_api.core.errors import UnauthorizedError


def build_auth_verifier(
    settings: Settings, fetcher: JwksFetcher | None = None
) -> AuthVerifier | None:
    """Return the verifier, or None when SUPABASE_URL is not configured (fail closed)."""
    issuer, jwks_url = settings.jwt_issuer, settings.jwks_url
    if not issuer or not jwks_url:
        return None
    jwks_fetcher = fetcher or make_http_fetcher(
        jwks_url,
        settings.jwks_fetch_timeout_seconds,
        allow_http=settings.app_env in ("development", "test"),
    )
    cache = JwksCache(jwks_fetcher, ttl_seconds=settings.jwks_cache_ttl_seconds)
    return SupabaseJwtVerifier(
        issuer=issuer,
        audience=settings.supabase_jwt_audience,
        algorithms=list(settings.supabase_jwt_algorithms),
        jwks=cache,
        legacy_secret=settings.supabase_jwt_legacy_secret,
        leeway_seconds=settings.jwt_leeway_seconds,
    )


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization")
    if not header:
        raise UnauthorizedError
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token or " " in token:
        raise InvalidTokenError
    return token


async def require_principal(request: Request) -> Principal:
    """Verify the bearer token. 401 when absent, invalid or auth is not configured."""
    verifier: AuthVerifier | None = getattr(request.app.state, "auth_verifier", None)
    if verifier is None:
        raise AuthNotConfiguredError
    return await verifier.verify(_bearer_token(request))


PrincipalDep = Annotated[Principal, Depends(require_principal)]
