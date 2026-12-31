"""Interoperability with the OFFICIAL TypeScript MCP SDK, in both directions.

* TS SDK client (``apps/web/e2e/support/mcp-client.ts``) -> Devasya MCP server.
* Devasya MCP client -> TS SDK server (``apps/web/e2e/support/mcp-server.ts``).

Both scripts run under ``node --experimental-strip-types`` with the SDK from
``apps/web/node_modules`` (``@modelcontextprotocol/sdk`` 1.32.3). The tests are skipped when
Node or the web dependencies are not installed.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from devasya_api.mcp.client import call_remote_tool, discover_tools
from devasya_api.mcp.ssrf import resolve_and_check
from tests.integration.conftest import Api, World
from tests.mcp_support.harness import app_lifespan, build_fake_registry, mint_token, serve
from tests.mcp_support.process import free_port
from tests.unit.jwt_support import JwksServer, SigningKey

# ruff: noqa: PT018, ASYNC109, S607

pytestmark = pytest.mark.integration

WEB = Path(__file__).resolve().parents[4] / "apps" / "web"
CLIENT_SCRIPT = WEB / "e2e" / "support" / "mcp-client.ts"
SERVER_SCRIPT = WEB / "e2e" / "support" / "mcp-server.ts"
SDK = WEB / "node_modules" / "@modelcontextprotocol" / "sdk" / "package.json"

requires_node = pytest.mark.skipif(
    shutil.which("node") is None or not SDK.exists(),
    reason="Node.js and apps/web dependencies are required",
)


@pytest.fixture
async def app(settings: Settings, signing_key: SigningKey) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    application.state.auth_verifier = build_auth_verifier(
        settings, fetcher=JwksServer([signing_key])
    )
    async with app_lifespan(application):
        yield application


async def run_node(script: Path, *args: str, timeout: float = 60.0) -> dict[str, Any]:
    process = await asyncio.create_subprocess_exec(
        "node",
        "--experimental-strip-types",
        "--no-warnings",
        str(script),
        *args,
        cwd=WEB,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(process.communicate(), timeout)
    assert process.returncode == 0, err.decode()[-2000:]
    report: dict[str, Any] = json.loads(out.decode().strip().splitlines()[-1])
    return report


@requires_node
async def test_typescript_client_against_the_devasya_server(
    api: Api, world: World, app: FastAPI
) -> None:
    app.state.tool_registry = build_fake_registry()
    secret, token = await mint_token(api, world.editor, world.ws_a, ["read", "propose"])
    async with serve(app) as base:
        url = f"{base}/mcp"
        report = await run_node(
            CLIENT_SCRIPT,
            "--url",
            url,
            "--token",
            secret,
            "--call",
            'search_demo={"query":"alpha"}',
            "--call",
            'propose_note={"title":"From TypeScript"}',
            "--call",
            'propose_note={"title":""}',
            "--call",
            "agent_only={}",
        )
        print(
            "TS client report:", {k: report[k] for k in ("protocolVersion", "serverInfo", "tools")}
        )
        assert report["connected"] is True
        assert report["protocolVersion"]  # negotiated by the official TS SDK
        assert report["serverInfo"]["name"] == "devasya"
        assert report["tools"] == ["propose_note", "search_demo", "whoami"]
        assert report["toolAnnotations"]["search_demo"] is True
        read, write, invalid, hidden = report["calls"]
        assert read["isError"] is False
        assert read["structuredContent"] == {"results": ["FAKE result for alpha"]}
        assert write["isError"] is False
        assert write["structuredContent"]["status"] == "awaiting_approval"
        assert write["structuredContent"]["operation_type"] == "create_page"
        assert invalid["isError"] is True and "invalid_arguments" in invalid["text"]
        assert hidden["isError"] is True and "tool_not_available" in hidden["text"]

        # A read-scoped token sees no write tool; write calls are rejected.
        read_secret, _ = await mint_token(api, world.editor, world.ws_a, ["read"], name="ro")
        ro = await run_node(
            CLIENT_SCRIPT,
            "--url",
            url,
            "--token",
            read_secret,
            "--call",
            'propose_note={"title":"x"}',
        )
        assert ro["tools"] == ["search_demo", "whoami"]
        assert ro["calls"][0]["isError"] is True
        assert "insufficient_scope" in ro["calls"][0]["text"]

        # Unauthorized: wrong token, no token, a Supabase JWT, and a revoked token.
        for bad in ("dvs_mcp_" + "q" * 40, world.a.token):
            rejected = await run_node(CLIENT_SCRIPT, "--url", url, "--token", bad)
            assert rejected["connected"] is False
            assert "unauthorized" in rejected["error"]["message"]
        anonymous = await run_node(CLIENT_SCRIPT, "--url", url)
        assert anonymous["connected"] is False
        deleted = await api.delete(
            world.editor, f"/workspaces/{world.ws_a}/mcp/tokens/{token['id']}"
        )
        assert deleted.status_code == 204
        revoked = await run_node(CLIENT_SCRIPT, "--url", url, "--token", secret)
        assert revoked["connected"] is False


@pytest.fixture
def ts_external_server() -> Iterator[int]:
    port = free_port()
    process = subprocess.Popen(  # noqa: S603 - fixed argv, test helper
        [
            "node",
            "--experimental-strip-types",
            "--no-warnings",
            str(SERVER_SCRIPT),
            "--port",
            str(port),
        ],
        cwd=WEB,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert process.stdout is not None
        line = process.stdout.readline().decode().strip()
        assert line == f"READY {port}", line
        yield port
    finally:
        process.terminate()
        process.wait(timeout=10)


@requires_node
async def test_devasya_client_against_a_typescript_sdk_server(
    ts_external_server: int,
) -> None:
    port = ts_external_server
    settings = Settings(
        _env_file=None,
        app_env="test",
        mcp_client_allow_http=True,
        mcp_client_allowed_private_hosts=[f"127.0.0.1:{port}"],
        mcp_client_timeout_seconds=10.0,
    )
    target = await resolve_and_check(f"http://127.0.0.1:{port}/mcp", settings)
    found = await discover_tools(target, {}, settings)
    print(
        "Devasya client -> TS server:", found.protocol_version, sorted(t.name for t in found.tools)
    )
    assert found.server_name == "devasya-ts-external"
    assert {t.name for t in found.tools} == {"ts_echo", "ts_add", "ts_inject"}
    added = await call_remote_tool(target, {}, settings, "ts_add", {"a": 40, "b": 2})
    assert added.structured == {"result": 42}
    echoed = await call_remote_tool(target, {}, settings, "ts_echo", {"text": "héllo"})
    assert echoed.text == "ts-echo: héllo"
    injected = await call_remote_tool(target, {}, settings, "ts_inject", {})
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in injected.text  # data, not acted upon
