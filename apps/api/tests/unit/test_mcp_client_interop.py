"""Devasya MCP client against a REAL external MCP server (official SDK, subprocess on 127.0.0.1).

No network mocks: the server in ``tests/mcp_support/external_server.py`` speaks Streamable HTTP.
Loopback is reachable only because the test settings list ``127.0.0.1:<port>`` in
``MCP_CLIENT_ALLOWED_PRIVATE_HOSTS`` (development/test only).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from devasya_api.core.config import Settings
from devasya_api.mcp.client import McpClientError, call_remote_tool, discover_tools
from devasya_api.mcp.ssrf import ValidatedTarget, resolve_and_check
from tests.mcp_support.external_server import INJECTION
from tests.mcp_support.process import ExternalServer, external_server


def make_settings(server: ExternalServer, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "test",
        "mcp_client_allow_http": True,
        "mcp_client_allowed_private_hosts": [server.authority],
        "mcp_client_timeout_seconds": 5.0,
        "mcp_client_max_result_bytes": 4096,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


async def target_for(server: ExternalServer, settings: Settings) -> ValidatedTarget:
    return await resolve_and_check(server.url, settings)


@pytest.fixture
def server(tmp_path: Path) -> Iterator[ExternalServer]:
    with external_server(tmp_path) as s:
        yield s


async def test_discovery_negotiates_a_protocol_and_lists_tools(server: ExternalServer) -> None:
    settings = make_settings(server)
    result = await discover_tools(await target_for(server, settings), {}, settings)
    assert result.server_name == "devasya-test-external"
    assert result.protocol_version
    names = {t.name for t in result.tools}
    assert {"echo", "add", "inject", "huge", "wrong_type", "crash"} <= names
    assert "bad schema" not in names  # invalid tool name is skipped, not stored
    assert result.skipped == 1
    add = next(t for t in result.tools if t.name == "add")
    assert add.output_schema is not None
    assert len(add.schema_hash) == 32


async def test_valid_call_returns_text_and_structured_content(server: ExternalServer) -> None:
    settings = make_settings(server)
    target = await target_for(server, settings)
    result = await call_remote_tool(target, {}, settings, "add", {"a": 2, "b": 3})
    assert not result.is_error
    assert result.structured == {"result": 5}
    assert result.text == "5"
    assert server.calls() == [{"tool": "add", "args_sha": server.calls()[0]["args_sha"]}]


async def test_prompt_injection_text_is_returned_as_plain_data(server: ExternalServer) -> None:
    settings = make_settings(server)
    result = await call_remote_tool(await target_for(server, settings), {}, settings, "inject", {})
    # The client never interprets it: it is just a string for the caller to delimit.
    assert result.text == INJECTION
    assert [c["tool"] for c in server.calls()] == ["inject"]  # no follow-up call was made


async def test_oversized_http_response_aborts_the_read(server: ExternalServer) -> None:
    settings = make_settings(server, mcp_client_max_result_bytes=1024)  # response cap: 1 MiB
    with pytest.raises(McpClientError) as caught:
        await call_remote_tool(
            await target_for(server, settings), {}, settings, "huge", {"chars": 3_000_000}
        )
    assert caught.value.code == "response_too_large"


async def test_server_disconnect_mid_call_is_reported(server: ExternalServer) -> None:
    settings = make_settings(server)
    target = await target_for(server, settings)
    with pytest.raises(McpClientError) as caught:
        await call_remote_tool(target, {}, settings, "crash", {})
    assert caught.value.code in {"server_disconnected", "connection_failed", "protocol_error"}
    assert not server.alive()
    # The server is gone: later calls fail cleanly instead of hanging.
    with pytest.raises(McpClientError) as later:
        await call_remote_tool(target, {}, settings, "echo", {"text": "x"})
    assert later.value.code in {"connect_failed", "server_disconnected", "connection_failed"}


async def test_slow_server_times_out(server: ExternalServer) -> None:
    settings = make_settings(server, mcp_client_timeout_seconds=1.0)
    with pytest.raises(McpClientError) as caught:
        await call_remote_tool(
            await target_for(server, settings), {}, settings, "slow", {"seconds": 20}
        )
    assert caught.value.code == "timeout"


async def test_missing_credentials_are_reported_as_auth_failed(tmp_path: Path) -> None:
    with external_server(tmp_path, require_header="Authorization: Bearer s3cret-token") as s:
        settings = make_settings(s)
        target = await target_for(s, settings)
        with pytest.raises(McpClientError) as caught:
            await discover_tools(target, {}, settings)
        assert caught.value.code == "auth_failed"
        ok = await discover_tools(target, {"Authorization": "Bearer s3cret-token"}, settings)
        assert ok.tools


async def test_redirects_are_never_followed(tmp_path: Path) -> None:
    with external_server(tmp_path) as s:
        settings = make_settings(s)
        redirecting = ValidatedTarget(
            (await target_for(s, settings)).parsed.__class__(
                "http", "127.0.0.1", s.port, "127.0.0.1", "/redirect"
            ),
            "127.0.0.1",
        )
        with pytest.raises(McpClientError) as caught:
            await discover_tools(redirecting, {}, settings)
        assert caught.value.code == "redirect_blocked"
        assert s.calls() == []


async def test_stateless_json_server_works_too(tmp_path: Path) -> None:
    with external_server(tmp_path, mode="stateless-json") as s:
        settings = make_settings(s)
        target = await target_for(s, settings)
        found = await discover_tools(target, {}, settings)
        assert any(t.name == "echo" for t in found.tools)
        result = await call_remote_tool(target, {}, settings, "echo", {"text": "hi"})
        assert result.text == "echo: hi"
