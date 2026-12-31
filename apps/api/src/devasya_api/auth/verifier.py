"""Supabase JWT verification (asymmetric via JWKS, optional legacy HS256)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import jwt
from pydantic import SecretStr

from devasya_api.auth.errors import InvalidTokenError, TokenExpiredError
from devasya_api.auth.jwks import JwksCache
from devasya_api.auth.protocols import Principal

logger = logging.getLogger(__name__)

_KEY_TYPES: dict[str, str] = {"ES256": "EC", "RS256": "RSA", "EdDSA": "OKP"}
_EC_CURVES: dict[str, str] = {"ES256": "P-256"}
_MAX_TOKEN_BYTES = 8192
_KEPT_CLAIMS = ("iss", "aud", "exp", "iat", "role", "aal")


class SupabaseJwtVerifier:
    """Verifies access tokens. Rejects anything it cannot positively verify."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        algorithms: list[str],
        jwks: JwksCache,
        legacy_secret: SecretStr | None = None,
        leeway_seconds: int = 10,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._asymmetric = frozenset(a for a in algorithms if a in _KEY_TYPES)
        self._jwks = jwks
        self._legacy_secret = legacy_secret
        self._leeway = leeway_seconds

    async def verify(self, token: str) -> Principal:
        if not token or len(token) > _MAX_TOKEN_BYTES:
            raise InvalidTokenError
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise InvalidTokenError from exc
        alg = header.get("alg")
        if not isinstance(alg, str):
            raise InvalidTokenError
        key = await self._resolve_key(alg, header.get("kid"))
        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=[alg],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={
                    "require": ["exp", "sub", "iss", "aud"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_nbf": True,
                    "verify_iat": True,
                    "verify_aud": True,
                    "verify_iss": True,
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise TokenExpiredError from exc
        except jwt.PyJWTError as exc:
            raise InvalidTokenError from exc
        return _principal_from_claims(claims)

    async def _resolve_key(self, alg: str, kid: object) -> Any:
        if alg == "HS256":
            if self._legacy_secret is None:
                raise InvalidTokenError
            return self._legacy_secret.get_secret_value()
        if alg not in self._asymmetric:  # includes "none", HS384/512, anything unknown
            raise InvalidTokenError
        if not isinstance(kid, str) or not kid:
            raise InvalidTokenError
        jwk = await self._jwks.get_key(kid)  # JwksUnavailableError propagates (fail closed)
        if jwk is None:
            raise InvalidTokenError
        if jwk.get("kty") != _KEY_TYPES[alg]:
            raise InvalidTokenError
        if "alg" in jwk and jwk["alg"] != alg:
            raise InvalidTokenError
        if alg in _EC_CURVES and jwk.get("crv") != _EC_CURVES[alg]:
            raise InvalidTokenError
        try:
            return jwt.PyJWK(dict(jwk), algorithm=alg).key
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise InvalidTokenError from exc


def _principal_from_claims(claims: Mapping[str, Any]) -> Principal:
    sub = claims.get("sub")
    if not isinstance(sub, str):
        raise InvalidTokenError
    try:
        user_id = UUID(sub)
    except ValueError as exc:
        raise InvalidTokenError from exc
    if str(user_id) != sub:  # canonical lowercase hyphenated form only
        raise InvalidTokenError
    if claims.get("role") != "authenticated":
        raise InvalidTokenError
    anonymous = claims.get("is_anonymous", False)
    if anonymous is not False:
        raise InvalidTokenError
    metadata = claims.get("user_metadata")
    meta: Mapping[str, Any] = metadata if isinstance(metadata, dict) else {}
    session_id = claims.get("session_id")
    return Principal(
        user_id=user_id,
        email=_text(claims.get("email"), 320),
        display_name=_text(meta.get("full_name") or meta.get("name"), 200),
        avatar_url=_https_url(meta.get("avatar_url") or meta.get("picture")),
        session_id=session_id if isinstance(session_id, str) and session_id else None,
        claims={k: claims[k] for k in _KEPT_CLAIMS if k in claims},
    )


def _text(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned[:limit] if cleaned else None


def _https_url(value: object) -> str | None:
    if isinstance(value, str) and value.startswith("https://") and len(value) <= 2048:
        return value
    return None
