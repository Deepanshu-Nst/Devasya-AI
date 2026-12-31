"""Runtime-generated signing keys and tokens for tests. Nothing here is a static secret."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa

ISSUER = "https://auth.devasya.test/auth/v1"
AUDIENCE = "authenticated"


@dataclass
class SigningKey:
    kid: str
    private_key: Any
    alg: str = "ES256"

    def jwk(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(
            jwt.algorithms.get_default_algorithms()[self.alg].to_jwk(self.private_key.public_key())
        )
        data.update({"kid": self.kid, "use": "sig", "alg": self.alg})
        return data


def make_ec_key(kid: str | None = None) -> SigningKey:
    return SigningKey(kid or uuid4().hex, ec.generate_private_key(ec.SECP256R1()))


def make_rsa_key(kid: str | None = None) -> SigningKey:
    return SigningKey(
        kid or uuid4().hex, rsa.generate_private_key(public_exponent=65537, key_size=2048), "RS256"
    )


def claims_for(
    user_id: UUID | str | None = None, *, now: float | None = None, **overrides: Any
) -> dict[str, Any]:
    ts = int(now if now is not None else time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": str(user_id or uuid4()),
        "role": "authenticated",
        "iat": ts,
        "exp": ts + 3600,
        "email": "person@example.test",
        "session_id": str(uuid4()),
        "user_metadata": {
            "full_name": "Test Person",
            "avatar_url": "https://img.example.test/a.png",
        },
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not ...}


def sign(
    key: SigningKey,
    claims: Mapping[str, Any],
    *,
    headers: Mapping[str, Any] | None = None,
    alg: str | None = None,
) -> str:
    hdrs: dict[str, Any] = {"kid": key.kid}
    hdrs.update(headers or {})
    return jwt.encode(dict(claims), key.private_key, algorithm=alg or key.alg, headers=hdrs)


@dataclass
class JwksServer:
    """Injectable fetcher that serves a mutable key set and counts fetches."""

    keys: list[SigningKey] = field(default_factory=list)
    fail: bool = False
    calls: int = 0

    async def __call__(self) -> Mapping[str, Any]:
        self.calls += 1
        if self.fail:
            raise ConnectionError("simulated JWKS outage")
        return {"keys": [k.jwk() for k in self.keys]}
