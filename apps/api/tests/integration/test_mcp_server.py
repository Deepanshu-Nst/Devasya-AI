"""The Devasya MCP server over REAL HTTP (uvicorn) with the official Python SDK client.

Real: Streamable HTTP transport and protocol (SDK server and SDK client), bearer-token
resolution through ``app_security.resolve_mcp_token`` in PostgreSQL, registry authorization,
RLS, ``tool_invocations`` audit rows, Redis rate limit. Fake: only the tool implementations
(``tests/mcp_support/harness.py``), which W2 replaces with the workspace tools.
"""

# ruff: noqa: PT018

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from mcp import MCPError
from sqlalchemy import text

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from tests.integration.conftest import Actor, Api, World
from tests.mcp_support.harness import (
    app_lifespan,
    build_fake_registry,
    mint_token,
    python_client,
    serve,
    token_hash,
)
from tests.unit.jwt_support import JwksServer, SigningKey

pytestmark = pytest.mark.integration

READ_TOOLS = {"search_demo", "whoami"}
WRITE_TOOLS = {"propose_note"}


@pytest.fixture
async def app(settings: Settings, signing_key: SigningKey) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    application.state.auth_verifier = build_auth_verifier(
        settings, fetcher=JwksServer([signing_key])
    )
    async with app_lifespan(application):
        yield application


@pytest.fixture
async def base_url(app: FastAPI) -> AsyncIterator[str]:
    app.state.tool_registry = build_fake_registry()
    async with serve(app) as url:
        yield url


def error_code(result: Any) -> str:
    """The stable code of an ``isError`` result (``_meta`` and the text prefix)."""
    code = str(result.meta["devasya/error"]["code"])
    assert result.content[0].text.startswith(f"{code}: ")
    return code


def mcp_url(base: str) -> str:
    return f"{base}/mcp"


async def audit_rows(as_user: Any, owner: Actor, workspace_id: UUID) -> list[dict[str, Any]]:
    async with as_user(owner.user_id) as s:
        rows = await s.execute(
            text(
                "SELECT origin, tool_name, permission, status, error_code, mcp_token_id, "
                "changeset_id, arguments::text AS arguments, result_summary::text AS summary "
                "FROM tool_invocations WHERE workspace_id = :w ORDER BY created_at, id"
            ),
            {"w": workspace_id},
        )
        return [dict(r._mapping) for r in rows]


# --------------------------------------------------------------------------- protocol
async def test_python_sdk_client_negotiates_protocol_and_lists_read_tools(
    api: Api, world: World, base_url: str
) -> None:
    secret, _ = await mint_token(api, world.a, world.ws_a, ["read"])
    async with python_client(mcp_url(base_url), secret) as client:
        assert client.protocol_version  # whatever the SDK negotiated with the SDK server
        assert client.server_info is not None and client.server_info.name == "devasya"
        tools = (await client.list_tools()).tools
    names = {t.name for t in tools}
    assert names == READ_TOOLS  # no write tool for a read-scoped token, no agent-only tool
    search = next(t for t in tools if t.name == "search_demo")
    assert search.input_schema["required"] == ["query"]
    assert search.annotations is not None and search.annotations.read_only_hint is True


async def test_read_tool_returns_structured_and_text_content_for_the_token_identity(
    api: Api, world: World, base_url: str, as_user: Any
) -> None:
    secret, token = await mint_token(api, world.a, world.ws_a, ["read"])
    async with python_client(mcp_url(base_url), secret) as client:
        result = await client.call_tool("whoami", {})
    assert not result.is_error
    out = result.structured_content
    assert out["user_id"] == str(world.a.user_id)
    assert out["workspace_id"] == str(world.ws_a)
    assert out["origin"] == "mcp_server"
    assert out["scopes"] == ["read"]
    assert out["mcp_token_id"] == token["id"]
    assert result.content and "mcp_server" in result.content[0].text  # type: ignore[union-attr]
    rows = await audit_rows(as_user, world.a, world.ws_a)
    assert [(r["origin"], r["tool_name"], r["status"]) for r in rows] == [
        ("mcp_server", "whoami", "succeeded")
    ]
    assert str(rows[0]["mcp_token_id"]) == token["id"]
    assert secret not in rows[0]["arguments"] + rows[0]["summary"]


async def test_write_tool_returns_a_pending_changeset_reference(
    api: Api, world: World, base_url: str, as_user: Any
) -> None:
    secret, _ = await mint_token(api, world.editor, world.ws_a, ["read", "propose"])
    async with python_client(mcp_url(base_url), secret) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert names == READ_TOOLS | WRITE_TOOLS
        result = await client.call_tool("propose_note", {"title": "Plan"})
    assert not result.is_error
    out = result.structured_content
    assert out["status"] == "awaiting_approval"
    assert out["requires_approval"] is True
    assert out["operation_type"] == "create_page"
    assert "Nothing has been changed" in result.content[0].text  # type: ignore[union-attr]
    rows = await audit_rows(as_user, world.editor, world.ws_a)
    assert rows[-1]["permission"] == "write"
    assert rows[-1]["status"] == "awaiting_approval"


async def test_read_scope_cannot_see_or_call_write_tools(
    api: Api, world: World, base_url: str, as_user: Any
) -> None:
    secret, _ = await mint_token(api, world.editor, world.ws_a, ["read"])
    async with python_client(mcp_url(base_url), secret) as client:
        assert "propose_note" not in {t.name for t in (await client.list_tools()).tools}
        result = await client.call_tool("propose_note", {"title": "Sneaky"})
    assert result.is_error
    assert error_code(result) == "insufficient_scope"
    rows = await audit_rows(as_user, world.editor, world.ws_a)
    assert [(r["tool_name"], r["status"], r["error_code"]) for r in rows] == [
        ("propose_note", "denied", "insufficient_scope")
    ]


async def test_agent_only_and_unknown_tools_are_not_callable(
    api: Api, world: World, base_url: str
) -> None:
    secret, _ = await mint_token(api, world.a, world.ws_a, ["read", "propose"])
    async with python_client(mcp_url(base_url), secret) as client:
        for name in ("agent_only", "no_such_tool", "../etc/passwd"):
            result = await client.call_tool(name, {})
            assert result.is_error, name
            assert error_code(result) in {"tool_not_available", "unknown_tool"}


async def test_invalid_and_unknown_arguments_are_tool_errors(
    api: Api, world: World, base_url: str
) -> None:
    secret, _ = await mint_token(api, world.a, world.ws_a, ["read"])
    async with python_client(mcp_url(base_url), secret) as client:
        for arguments in ({}, {"query": ""}, {"query": "ok", "workspace_id": str(uuid4())}):
            result = await client.call_tool("search_demo", arguments)
            assert result.is_error
            assert error_code(result) == "invalid_arguments"


async def test_role_is_checked_at_call_time_not_at_token_creation(
    api: Api, world: World, base_url: str, as_user: Any
) -> None:
    secret, _ = await mint_token(api, world.editor, world.ws_a, ["read", "propose"])
    async with as_user(world.a.user_id) as s:
        await s.execute(
            text("UPDATE memberships SET role = 'viewer' WHERE workspace_id = :w AND user_id = :u"),
            {"w": world.ws_a, "u": world.editor.user_id},
        )
    async with python_client(mcp_url(base_url), secret) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert names == READ_TOOLS  # demoted: write tools disappear
        denied = await client.call_tool("propose_note", {"title": "x"})
    assert denied.is_error
    assert error_code(denied) == "forbidden"


# --------------------------------------------------------------------------- authentication
async def raw_post(base: str, token: str | None, **headers: str) -> httpx.Response:
    all_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        **headers,
    }
    if token is not None:
        all_headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    async with httpx.AsyncClient() as http:
        return await http.post(mcp_url(base), json=body, headers=all_headers)


async def test_missing_malformed_and_unknown_tokens_get_401_with_challenge(
    base_url: str,
) -> None:
    for token in (None, "abc", "dvs_mcp_" + "x" * 40, "dvs_mcp_short"):
        response = await raw_post(base_url, token)
        assert response.status_code == 401, token
        assert response.headers["www-authenticate"].startswith("Bearer")
        assert response.json()["error"]["code"] == "unauthorized"


async def test_supabase_jwts_are_not_accepted_on_the_mcp_endpoint(
    world: World, base_url: str
) -> None:
    response = await raw_post(base_url, world.a.token)
    assert response.status_code == 401


async def test_revoked_token_stops_working(api: Api, world: World, base_url: str) -> None:
    secret, token = await mint_token(api, world.a, world.ws_a, ["read"])
    assert (await raw_post(base_url, secret)).status_code == 200
    r = await api.delete(world.a, f"/workspaces/{world.ws_a}/mcp/tokens/{token['id']}")
    assert r.status_code == 204
    revoked = await raw_post(base_url, secret)
    assert revoked.status_code == 401
    assert revoked.headers["www-authenticate"].startswith("Bearer")


async def test_expired_token_is_rejected(world: World, base_url: str, as_user: Any) -> None:
    from devasya_api.mcp.tokens import generate_token

    secret = generate_token()
    async with as_user(world.a.user_id) as s:
        await s.execute(
            text(
                "INSERT INTO mcp_access_tokens (workspace_id, user_id, name, token_hash, "
                "token_prefix, scopes, expires_at) VALUES (:w, :u, 'old', :h, :p, '{read}', "
                "now() - interval '1 minute')"
            ),
            {"w": world.ws_a, "u": world.a.user_id, "h": token_hash(secret), "p": secret[:12]},
        )
    assert (await raw_post(base_url, secret)).status_code == 401


async def test_token_of_a_removed_member_is_rejected(api: Api, world: World, base_url: str) -> None:
    secret, _ = await mint_token(api, world.editor, world.ws_a, ["read"])
    assert (await raw_post(base_url, secret)).status_code == 200
    r = await api.delete(world.a, f"/workspaces/{world.ws_a}/members/{world.editor.user_id}")
    assert r.status_code == 204
    assert (await raw_post(base_url, secret)).status_code == 401


async def test_a_token_only_ever_acts_in_its_own_workspace(
    api: Api, world: World, base_url: str
) -> None:
    secret_a, _ = await mint_token(api, world.a, world.ws_a, ["read"])
    secret_b, _ = await mint_token(api, world.b, world.ws_b, ["read"])
    async with python_client(mcp_url(base_url), secret_a) as ca:
        assert (await ca.call_tool("whoami", {})).structured_content["workspace_id"] == str(
            world.ws_a
        )
        # Smuggling another workspace id is an unknown argument, never a switch of tenant.
        smuggled = await ca.call_tool("whoami", {"workspace_id": str(world.ws_b)})
        assert smuggled.is_error
    async with python_client(mcp_url(base_url), secret_b) as cb:
        out = (await cb.call_tool("whoami", {})).structured_content
        assert out["workspace_id"] == str(world.ws_b)
        assert out["user_id"] == str(world.b.user_id)


async def test_python_sdk_client_without_a_valid_token_cannot_connect(
    base_url: str,
) -> None:
    with pytest.raises((MCPError, Exception)) as caught:
        async with python_client(mcp_url(base_url), "dvs_mcp_" + "y" * 40):
            pytest.fail("connected without a valid token")
    assert not isinstance(caught.value, pytest.fail.Exception)


# --------------------------------------------------------------------------- transport security
async def test_dns_rebinding_protection_rejects_foreign_origin_and_host(
    api: Api, world: World, base_url: str
) -> None:
    secret, _ = await mint_token(api, world.a, world.ws_a, ["read"])
    evil_origin = await raw_post(base_url, secret, Origin="https://evil.example")
    assert evil_origin.status_code == 403
    evil_host = await raw_post(base_url, secret, Host="rebind.evil.example")
    assert evil_host.status_code == 421
    ok = await raw_post(base_url, secret, Origin="http://localhost:3000")
    assert ok.status_code == 200


async def test_oversized_request_bodies_are_rejected(api: Api, world: World, base_url: str) -> None:
    secret, _ = await mint_token(api, world.a, world.ws_a, ["read"])
    async with httpx.AsyncClient() as http:
        response = await http.post(
            mcp_url(base_url),
            content=b'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{"x":"'
            + b"a" * (2 * 1024 * 1024)
            + b'"}}',
            headers={
                "Authorization": f"Bearer {secret}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )
    assert response.status_code == 413


# --------------------------------------------------------------------------- rate limit
async def test_per_token_rate_limit(api: Api, world: World, base_url: str, app: FastAPI) -> None:
    app.state.settings.mcp_rate_limit_per_minute = 3
    limited, _ = await mint_token(api, world.a, world.ws_a, ["read"], name="limited")
    other, _ = await mint_token(api, world.a, world.ws_a, ["read"], name="other")
    codes = [(await raw_post(base_url, limited)).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200]
    assert codes[3:] == [429, 429]
    blocked = await raw_post(base_url, limited)
    assert blocked.headers["retry-after"].isdigit()
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert (await raw_post(base_url, other)).status_code == 200  # limits are per token


# --------------------------------------------------------------------------- token API
async def test_token_secret_is_shown_once_and_only_a_hash_is_stored(
    api: Api, world: World, app_engine: Any
) -> None:
    r = await api.post(
        world.a,
        f"/workspaces/{world.ws_a}/mcp/tokens",
        {"name": "  Claude Desktop ", "scopes": ["propose", "read"], "expires_in_days": 7},
    )
    assert r.status_code == 201
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    secret = body["secret"]
    token = body["token"]
    assert secret.startswith("dvs_mcp_") and len(secret) == 48
    assert token["token_prefix"] == secret[:12]
    assert token["name"] == "Claude Desktop"
    assert token["scopes"] == ["read", "propose"]
    assert token["expires_at"] and token["revoked_at"] is None
    assert secret not in str(token)

    listed = await api.get(world.a, f"/workspaces/{world.ws_a}/mcp/tokens")
    assert listed.status_code == 200
    assert secret not in listed.text and "token_hash" not in listed.text
    assert [t["id"] for t in listed.json()] == [token["id"]]

    # The restricted API role cannot read the hash back, even for its own token.
    async with app_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, false)"), {"u": str(world.a.user_id)}
        )
        with pytest.raises(Exception, match="permission denied"):
            await conn.execute(text("SELECT token_hash FROM mcp_access_tokens"))


async def test_token_api_is_private_to_the_owner_of_the_token(api: Api, world: World) -> None:
    _, mine = await mint_token(api, world.editor, world.ws_a, ["read"])
    others = await api.get(world.a, f"/workspaces/{world.ws_a}/mcp/tokens")
    assert others.json() == []  # even the workspace owner cannot see an editor's tokens
    r = await api.delete(world.a, f"/workspaces/{world.ws_a}/mcp/tokens/{mine['id']}")
    assert r.status_code == 404
    outsider = await api.get(world.b, f"/workspaces/{world.ws_a}/mcp/tokens")
    assert outsider.status_code == 404
    created = await api.post(
        world.b, f"/workspaces/{world.ws_a}/mcp/tokens", {"name": "x", "scopes": ["read"]}
    )
    assert created.status_code == 404
    assert (
        await api.delete(world.editor, f"/workspaces/{world.ws_a}/mcp/tokens/{uuid4()}")
    ).status_code == 404


async def test_token_creation_validation(api: Api, world: World) -> None:
    path = f"/workspaces/{world.ws_a}/mcp/tokens"
    for body in (
        {"name": "", "scopes": ["read"]},
        {"name": "x", "scopes": []},
        {"name": "x", "scopes": ["admin"]},
        {"name": "x", "scopes": ["read"], "expires_in_days": 0},
        {"name": "x", "scopes": ["read"], "expires_in_days": 4000},
        {"name": "x", "scopes": ["read"], "extra": 1},
    ):
        assert (await api.post(world.a, path, body)).status_code == 422, body
    viewer = await api.post(world.viewer, path, {"name": "v", "scopes": ["read", "propose"]})
    assert viewer.status_code == 403
    assert (
        await api.post(world.viewer, path, {"name": "v", "scopes": ["read"]})
    ).status_code == 201


# --------------------------------------------------------------------------- secrecy in logs
async def test_tokens_never_appear_in_logs_or_audit_rows(
    api: Api,
    world: World,
    base_url: str,
    as_user: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    secret, _ = await mint_token(api, world.a, world.ws_a, ["read"])
    async with python_client(mcp_url(base_url), secret) as client:
        await client.list_tools()
        await client.call_tool("search_demo", {"query": "needle"})
    await raw_post(base_url, "dvs_mcp_" + "z" * 40)  # a rejected attempt
    logged = "\n".join(f"{r.getMessage()} {getattr(r, '__dict__', {})}" for r in caplog.records)
    assert secret not in logged
    assert "z" * 40 not in logged
    rows = await audit_rows(as_user, world.a, world.ws_a)
    assert secret not in repr(rows)
    assert any("mcp connection opened" in r.getMessage() for r in caplog.records)
