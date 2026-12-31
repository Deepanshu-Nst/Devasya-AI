from __future__ import annotations

import time
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from tests.unit.jwt_support import JwksServer, claims_for, make_ec_key, sign

KEY = make_ec_key()


@pytest.fixture
async def auth_client() -> AsyncIterator[tuple[AsyncClient, FastAPI]]:
    settings = Settings(_env_file=None, app_env="test", supabase_url="https://auth.devasya.test")
    app = create_app(settings)
    app.state.auth_verifier = build_auth_verifier(settings, fetcher=JwksServer([KEY]))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, app


def _assert_401(r_status: int, body: dict[str, object], code: str, headers: dict[str, str]) -> None:
    assert r_status == 401
    assert headers["www-authenticate"] == "Bearer"
    error = body["error"]
    assert isinstance(error, dict)
    assert error["code"] == code
    assert set(error) == {"code", "message", "request_id", "details"}


@pytest.mark.parametrize(
    ("header", "code"),
    [
        (None, "unauthorized"),
        ("Basic abc", "invalid_token"),
        ("Bearer", "invalid_token"),
        ("Bearer not.a.jwt", "invalid_token"),
    ],
)
async def test_401_envelope(
    auth_client: tuple[AsyncClient, FastAPI], header: str | None, code: str
) -> None:
    client, _ = auth_client
    r = await client.get("/api/v1/me", headers={"Authorization": header} if header else {})
    _assert_401(r.status_code, r.json(), code, dict(r.headers))


async def test_expired_token_code(auth_client: tuple[AsyncClient, FastAPI]) -> None:
    client, _ = auth_client
    past = int(time.time()) - 7200
    token = sign(KEY, claims_for(uuid4(), now=past, exp=past + 60))
    r = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    _assert_401(r.status_code, r.json(), "token_expired", dict(r.headers))


async def test_service_role_rejected(auth_client: tuple[AsyncClient, FastAPI]) -> None:
    client, _ = auth_client
    token = sign(KEY, claims_for(uuid4(), role="service_role"))
    r = await client.post("/api/v1/me/bootstrap", headers={"Authorization": f"Bearer {token}"})
    _assert_401(r.status_code, r.json(), "invalid_token", dict(r.headers))


async def test_jwks_outage_is_503_and_fails_closed() -> None:
    settings = Settings(_env_file=None, app_env="test", supabase_url="https://auth.devasya.test")
    app = create_app(settings)
    app.state.auth_verifier = build_auth_verifier(settings, fetcher=JwksServer([KEY], fail=True))
    token = sign(KEY, claims_for(uuid4()))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "auth_unavailable"


async def test_unconfigured_is_fail_closed(app: FastAPI, client: AsyncClient) -> None:
    assert app.state.auth_verifier is None
    r = await client.get("/api/v1/workspaces", headers={"Authorization": "Bearer x"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "auth_not_configured"
    assert r.headers["www-authenticate"] == "Bearer"


def test_verifier_built_only_with_supabase_url() -> None:
    assert build_auth_verifier(Settings(_env_file=None, app_env="test")) is None
    configured = Settings(_env_file=None, app_env="test", supabase_url="https://x.test")
    assert build_auth_verifier(configured) is not None


def test_legacy_secret_never_in_settings_repr() -> None:
    s = Settings(_env_file=None, app_env="test", supabase_jwt_legacy_secret=SecretStr("shh-value"))
    assert "shh-value" not in repr(s)
