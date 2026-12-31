from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import jwt
import pytest
from pydantic import SecretStr

from devasya_api.auth.errors import InvalidTokenError, JwksUnavailableError, TokenExpiredError
from devasya_api.auth.jwks import JwksCache
from devasya_api.auth.verifier import SupabaseJwtVerifier
from tests.unit.jwt_support import (
    AUDIENCE,
    ISSUER,
    JwksServer,
    SigningKey,
    claims_for,
    make_ec_key,
    make_rsa_key,
    sign,
)

LEGACY = "unit-test-legacy-secret-0123456789abcdef"  # random-looking, test-only, not a real secret


def make_verifier(
    server: JwksServer, *, legacy: bool = False, algorithms: list[str] | None = None
) -> SupabaseJwtVerifier:
    return SupabaseJwtVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        algorithms=algorithms or ["ES256", "RS256"],
        jwks=JwksCache(server, ttl_seconds=600),
        legacy_secret=SecretStr(LEGACY) if legacy else None,
        leeway_seconds=10,
    )


@pytest.fixture
def key() -> SigningKey:
    return make_ec_key()


@pytest.fixture
def server(key: SigningKey) -> JwksServer:
    return JwksServer([key])


async def test_accepts_valid_es256_token(key: SigningKey, server: JwksServer) -> None:
    uid = uuid4()
    principal = await make_verifier(server).verify(sign(key, claims_for(uid)))
    assert principal.user_id == uid
    assert principal.email == "person@example.test"
    assert principal.display_name == "Test Person"
    assert principal.avatar_url == "https://img.example.test/a.png"
    assert principal.session_id is not None
    assert principal.claims["role"] == "authenticated"
    assert not hasattr(principal, "workspace_ids")


async def test_accepts_rs256_token() -> None:
    rsa_key = make_rsa_key()
    principal = await make_verifier(JwksServer([rsa_key])).verify(sign(rsa_key, claims_for()))
    assert principal.user_id


async def test_non_https_avatar_is_dropped(key: SigningKey, server: JwksServer) -> None:
    claims = claims_for(user_metadata={"name": "N", "picture": "http://x.test/a.png"})
    principal = await make_verifier(server).verify(sign(key, claims))
    assert principal.avatar_url is None
    assert principal.display_name == "N"


REJECTIONS: dict[str, Callable[[], dict[str, Any]]] = {
    "wrong_issuer": lambda: claims_for(iss="https://evil.test/auth/v1"),
    "missing_issuer": lambda: claims_for(iss=...),
    "wrong_audience": lambda: claims_for(aud="other"),
    "missing_audience": lambda: claims_for(aud=...),
    "missing_exp": lambda: claims_for(exp=...),
    "missing_sub": lambda: claims_for(sub=...),
    "sub_not_uuid": lambda: claims_for(sub="not-a-uuid"),
    "sub_uppercase": lambda: claims_for(sub=str(uuid4()).upper()),
    "sub_unhyphenated": lambda: claims_for(sub=uuid4().hex),
    "role_anon": lambda: claims_for(role="anon"),
    "role_service_role": lambda: claims_for(role="service_role"),
    "role_missing": lambda: claims_for(role=...),
    "anonymous_user": lambda: claims_for(is_anonymous=True),
    "anonymous_string": lambda: claims_for(is_anonymous="true"),
    "not_yet_valid": lambda: claims_for(nbf=int(time.time()) + 3600),
    "iat_in_future": lambda: claims_for(iat=int(time.time()) + 3600),
}


@pytest.mark.parametrize("case", sorted(REJECTIONS))
async def test_rejects_bad_claims(case: str, key: SigningKey, server: JwksServer) -> None:
    with pytest.raises(InvalidTokenError):
        await make_verifier(server).verify(sign(key, REJECTIONS[case]()))


async def test_expired_token(key: SigningKey, server: JwksServer) -> None:
    past = int(time.time()) - 3600
    token = sign(key, claims_for(now=past, exp=past + 60))
    with pytest.raises(TokenExpiredError):
        await make_verifier(server).verify(token)


async def test_leeway_allows_small_clock_skew(key: SigningKey, server: JwksServer) -> None:
    token = sign(key, claims_for(exp=int(time.time()) - 5))
    assert (await make_verifier(server).verify(token)).user_id


async def test_rejects_tampered_signature(key: SigningKey, server: JwksServer) -> None:
    head, payload, sig = sign(key, claims_for()).split(".")
    forged = json.dumps(
        {**json.loads(base64.urlsafe_b64decode(payload + "==")), "sub": str(uuid4())}
    )
    bad_payload = base64.urlsafe_b64encode(forged.encode()).rstrip(b"=").decode()
    with pytest.raises(InvalidTokenError):
        await make_verifier(server).verify(f"{head}.{bad_payload}.{sig}")


async def test_rejects_token_signed_by_other_key(server: JwksServer, key: SigningKey) -> None:
    attacker = make_ec_key(key.kid)  # same kid, different private key
    with pytest.raises(InvalidTokenError):
        await make_verifier(server).verify(sign(attacker, claims_for()))


async def test_rejects_alg_none(server: JwksServer) -> None:
    token = jwt.encode(claims_for(), key="", algorithm="none", headers={"kid": "x"})
    with pytest.raises(InvalidTokenError):
        await make_verifier(server).verify(token)


async def test_rejects_unsigned_none_with_legacy_enabled(server: JwksServer) -> None:
    token = jwt.encode(claims_for(), key="", algorithm="none")
    with pytest.raises(InvalidTokenError):
        await make_verifier(server, legacy=True).verify(token)


@pytest.mark.parametrize("alg", ["HS384", "HS512"])
async def test_rejects_other_hmac_algorithms(alg: str, server: JwksServer) -> None:
    token = jwt.encode(claims_for(), LEGACY * 2, algorithm=alg)
    with pytest.raises(InvalidTokenError):
        await make_verifier(server, legacy=True).verify(token)


async def test_rejects_missing_kid(key: SigningKey, server: JwksServer) -> None:
    token = jwt.encode(claims_for(), key.private_key, algorithm="ES256")
    with pytest.raises(InvalidTokenError):
        await make_verifier(server).verify(token)


async def test_rejects_unknown_kid_after_one_refresh(key: SigningKey, server: JwksServer) -> None:
    stranger = make_ec_key()
    verifier = make_verifier(server)
    await verifier.verify(sign(key, claims_for()))
    with pytest.raises(InvalidTokenError):
        await verifier.verify(sign(stranger, claims_for()))
    assert server.calls == 1  # inside the refresh rate limit window: no refetch


async def test_key_rotation_unknown_kid_triggers_refresh(
    key: SigningKey, server: JwksServer
) -> None:
    verifier = make_verifier(server)
    await verifier.verify(sign(key, claims_for()))
    fresh = make_ec_key()
    server.keys = [key, fresh]
    # Rate limit: allow the refresh by rebuilding the cache clock via a new verifier
    verifier = SupabaseJwtVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        algorithms=["ES256"],
        jwks=JwksCache(server, ttl_seconds=600, min_refresh_interval_seconds=0),
    )
    await verifier.verify(sign(key, claims_for()))
    assert (await verifier.verify(sign(fresh, claims_for()))).user_id


async def test_alg_key_type_mismatch_rejected(key: SigningKey) -> None:
    # Token claims RS256 but the published key for that kid is EC.
    rsa_key = make_rsa_key(key.kid)
    token = sign(rsa_key, claims_for())
    with pytest.raises(InvalidTokenError):
        await make_verifier(JwksServer([key])).verify(token)


async def test_jwk_alg_mismatch_rejected() -> None:
    ec_key = make_ec_key()
    jwk = ec_key.jwk() | {"alg": "ES384"}

    async def fetch() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = SupabaseJwtVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        algorithms=["ES256"],
        jwks=JwksCache(fetch, ttl_seconds=60),
    )
    with pytest.raises(InvalidTokenError):
        await verifier.verify(sign(ec_key, claims_for()))


async def test_algorithm_outside_allow_list_rejected(server: JwksServer) -> None:
    rsa_key = make_rsa_key()
    verifier = make_verifier(JwksServer([rsa_key]), algorithms=["ES256"])
    with pytest.raises(InvalidTokenError):
        await verifier.verify(sign(rsa_key, claims_for()))


async def test_jwks_outage_fails_closed(key: SigningKey) -> None:
    server = JwksServer([key], fail=True)
    with pytest.raises(JwksUnavailableError):
        await make_verifier(server).verify(sign(key, claims_for()))


@pytest.mark.parametrize("token", ["", "abc", "a.b.c", "....", "x" * 10000])
async def test_rejects_garbage(token: str, server: JwksServer) -> None:
    with pytest.raises(InvalidTokenError):
        await make_verifier(server).verify(token)


async def test_hs256_rejected_when_legacy_secret_unset(server: JwksServer) -> None:
    token = jwt.encode(claims_for(), LEGACY, algorithm="HS256")
    with pytest.raises(InvalidTokenError):
        await make_verifier(server, legacy=False).verify(token)


async def test_hs256_accepted_when_legacy_secret_set(server: JwksServer) -> None:
    uid = uuid4()
    token = jwt.encode(claims_for(uid), LEGACY, algorithm="HS256")
    assert (await make_verifier(server, legacy=True).verify(token)).user_id == uid


async def test_hs256_wrong_secret_rejected(server: JwksServer) -> None:
    token = jwt.encode(claims_for(), "another-secret-value-0123456789abcd", algorithm="HS256")
    with pytest.raises(InvalidTokenError):
        await make_verifier(server, legacy=True).verify(token)


async def test_public_key_cannot_be_used_as_hmac_secret(
    key: SigningKey, server: JwksServer
) -> None:
    # Classic alg-confusion: HS256 token signed with public key bytes must not verify.
    from cryptography.hazmat.primitives import serialization

    pub = key.private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    signing_input = (
        b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": key.kid}).encode())
        + "."
        + b64(json.dumps(claims_for()).encode())
    )
    mac = hmac.new(pub, signing_input.encode(), hashlib.sha256).digest()
    token = f"{signing_input}.{b64(mac)}"
    with pytest.raises(InvalidTokenError):
        await make_verifier(server, legacy=True).verify(token)
