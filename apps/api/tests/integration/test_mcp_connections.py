"""External MCP connections on real PostgreSQL against a REAL SDK MCP server (subprocess).

Real: the Streamable HTTP server (``tests/mcp_support/external_server.py``), the SDK client,
the SSRF-pinned transport, Fernet storage, RLS, the tool registry and the changeset approval
flow. The only test seam is ``app.state.mcp_resolver`` (DNS answers) in the SSRF API tests.
"""

# ruff: noqa: PT018

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from sqlalchemy import text

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from devasya_api.mcp.external import build_external_tools, load_external_bundles
from devasya_api.safety.injection import REDACTION
from devasya_api.tools.registry import ToolContext, ToolRegistry, ToolResult
from tests.integration.conftest import Actor, Api, World
from tests.mcp_support.external_server import INJECTION
from tests.mcp_support.harness import app_lifespan
from tests.mcp_support.process import ExternalServer, external_server
from tests.unit.jwt_support import JwksServer, SigningKey

pytestmark = pytest.mark.integration

KEY_A = Fernet.generate_key().decode()
KEY_B = Fernet.generate_key().decode()
SECRET = "sk-live-TOPSECRET-0123456789abcdef"  # noqa: S105 - test value


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://auth.devasya.test",
        mcp_encryption_keys=KEY_A,
        mcp_client_allow_http=True,
        mcp_client_timeout_seconds=5.0,
        mcp_client_max_result_bytes=4096,
    )


@pytest.fixture
async def app(settings: Settings, signing_key: SigningKey) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    application.state.auth_verifier = build_auth_verifier(
        settings, fetcher=JwksServer([signing_key])
    )
    async with app_lifespan(application):
        yield application


@pytest.fixture
def ext(tmp_path: Path, app: FastAPI) -> Iterator[ExternalServer]:
    with external_server(tmp_path) as server:
        app.state.settings.mcp_client_allowed_private_hosts.append(server.authority)
        yield server


# ----------------------------------------------------------------------------- helpers
def conns(ws: UUID) -> str:
    return f"/workspaces/{ws}/mcp/connections"


async def create(
    api: Api, actor: Actor, ws: UUID, url: str, name: str = "ext", **body: Any
) -> dict[str, Any]:
    r = await api.post(actor, conns(ws), {"name": name, "url": url, **body})
    assert r.status_code == 201, r.text
    created: dict[str, Any] = r.json()
    return created


async def run_test(api: Api, actor: Actor, ws: UUID, cid: str) -> dict[str, Any]:
    r = await api.post(actor, f"{conns(ws)}/{cid}/test")
    assert r.status_code == 200, r.text
    result: dict[str, Any] = r.json()
    return result


def tools_by_name(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["name"]: t for t in view["tools"]}


async def set_permission(
    api: Api, actor: Actor, ws: UUID, cid: str, tool: dict[str, Any], permission: str
) -> None:
    r = await api.patch(actor, f"{conns(ws)}/{cid}/tools/{tool['id']}", {"permission": permission})
    assert r.status_code == 200, r.text
    assert r.json()["permission"] == permission


async def connect_and_enable(
    api: Api,
    actor: Actor,
    ws: UUID,
    ext: ExternalServer,
    enable: dict[str, str],
    name: str = "ext",
) -> str:
    conn = await create(api, actor, ws, ext.url, name)
    result = await run_test(api, actor, ws, conn["id"])
    assert result["ok"], result
    tools = tools_by_name(result["connection"])
    for tool_name, permission in enable.items():
        await set_permission(api, actor, ws, conn["id"], tools[tool_name], permission)
    return str(conn["id"])


def agent_ctx(app: FastAPI, user_id: UUID, ws: UUID) -> ToolContext:
    return ToolContext(
        user_id=user_id,
        workspace_id=ws,
        origin="agent",
        session_factory=app.state.session_factory,
        settings=app.state.settings,
    )


async def registry_for(app: FastAPI, user_id: UUID, ws: UUID) -> ToolRegistry:
    bundles = await load_external_bundles(app.state.session_factory, user_id, ws)
    registry = ToolRegistry()
    for spec in build_external_tools(bundles, app.state.settings):
        registry.register(spec)
    return registry.freeze()


async def invoke(
    app: FastAPI, actor: Actor, ws: UUID, name: str, arguments: dict[str, Any]
) -> ToolResult:
    registry = await registry_for(app, actor.user_id, ws)
    return await registry.invoke(agent_ctx(app, actor.user_id, ws), name, arguments)


async def audit(as_user: Any, actor: Actor, ws: UUID) -> list[dict[str, Any]]:
    async with as_user(actor.user_id) as s:
        rows = await s.execute(
            text(
                "SELECT origin, tool_name, permission, status, error_code, mcp_connection_id, "
                "arguments::text AS arguments, result_summary::text AS summary "
                "FROM tool_invocations WHERE workspace_id = :w ORDER BY created_at, id"
            ),
            {"w": ws},
        )
        return [dict(r._mapping) for r in rows]


# ----------------------------------------------------------------------------- discovery
async def test_owner_connects_discovers_and_tools_start_disabled(
    api: Api, world: World, ext: ExternalServer
) -> None:
    conn = await create(api, world.a, world.ws_a, ext.url)
    assert conn["status"] == "untested" and conn["auth_type"] == "none" and conn["tools"] == []
    result = await run_test(api, world.a, world.ws_a, conn["id"])
    assert result["ok"] and result["error_code"] is None
    print("Devasya client negotiated protocol:", result["protocol_version"])
    assert result["protocol_version"]
    assert result["discovered"] == 8 and result["skipped_tools"] == 1  # "bad schema" skipped
    view = result["connection"]
    assert view["status"] == "connected" and view["last_checked_at"]
    assert view["server_info"]["name"] == "devasya-test-external"
    assert view["server_info"]["protocol_version"] == result["protocol_version"]
    tools = tools_by_name(view)
    assert set(tools) == {
        "echo",
        "add",
        "inject",
        "huge",
        "wrong_type",
        "crash",
        "slow",
        "delete_everything",
    }
    assert {t["permission"] for t in tools.values()} == {"disabled"}
    assert tools["add"]["output_schema"]["required"] == ["result"]
    print("Discovered tools:", sorted(tools))


async def test_members_read_but_only_owners_change_connections(
    api: Api, world: World, ext: ExternalServer
) -> None:
    conn = await create(api, world.a, world.ws_a, ext.url)
    path = f"{conns(world.ws_a)}/{conn['id']}"
    await run_test(api, world.a, world.ws_a, conn["id"])
    for member in (world.editor, world.viewer):
        listed = await api.get(member, conns(world.ws_a))
        assert listed.status_code == 200
        assert [c["name"] for c in listed.json()] == ["ext"] and listed.json()[0]["tools"]
        assert (await api.get(member, path)).status_code == 200
        assert (await api.get(member, path + "/invocations")).status_code == 200
        body = {"name": "x", "url": ext.url}
        assert (await api.post(member, conns(world.ws_a), body)).status_code == 403
        assert (await api.patch(member, path, {"enabled": False})).status_code == 403
        assert (await api.delete(member, path)).status_code == 403
        assert (await api.post(member, path + "/test")).status_code == 403
        tool_id = listed.json()[0]["tools"][0]["id"]
        r = await api.patch(member, f"{path}/tools/{tool_id}", {"permission": "read_only"})
        assert r.status_code == 403
    # Another tenant cannot even tell that the workspace or connection exists.
    for call in (api.get(world.b, conns(world.ws_a)), api.get(world.b, path)):
        assert (await call).status_code == 404
    assert (
        await api.post(world.b, conns(world.ws_a), {"name": "x", "url": ext.url})
    ).status_code == 404
    assert (await api.get(world.b, conns(world.ws_b))).json() == []


async def test_connection_validation_and_names(api: Api, world: World, ext: ExternalServer) -> None:
    await create(api, world.a, world.ws_a, ext.url, "ext")
    dup = await api.post(world.a, conns(world.ws_a), {"name": "ext", "url": ext.url})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "name_taken"
    for bad in (
        {"name": "has space", "url": ext.url},
        {"name": "", "url": ext.url},
        {"name": "x" * 41, "url": ext.url},
        {"name": "ok", "url": ext.url, "unknown": 1},
        {"name": "ok", "url": ext.url, "auth": {"type": "bearer"}},
        {
            "name": "ok",
            "url": ext.url,
            "auth": {"type": "header", "header_name": "Host", "value": "v"},
        },
        {
            "name": "ok",
            "url": ext.url,
            "auth": {"type": "header", "header_name": "bad name", "value": "v"},
        },
        {"name": "ok", "url": ext.url, "auth": {"type": "oauth"}},
    ):
        assert (await api.post(world.a, conns(world.ws_a), bad)).status_code == 422, bad


# ----------------------------------------------------------------------------- credentials
async def test_credentials_are_encrypted_at_rest_and_never_leave_the_server(
    api: Api,
    world: World,
    tmp_path: Path,
    app: FastAPI,
    as_user: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    with external_server(tmp_path, require_header=f"Authorization: Bearer {SECRET}") as server:
        app.state.settings.mcp_client_allowed_private_hosts.append(server.authority)
        created = await api.post(
            world.a,
            conns(world.ws_a),
            {"name": "secured", "url": server.url, "auth": {"type": "bearer", "token": SECRET}},
        )
        assert created.status_code == 201 and created.headers["cache-control"] == "no-store"
        cid = created.json()["id"]
        assert created.json()["auth_type"] == "bearer"
        result = await run_test(api, world.a, world.ws_a, cid)
        assert result["ok"], result  # the server only answers with the right credential
        tools = tools_by_name(result["connection"])
        await set_permission(api, world.a, world.ws_a, cid, tools["echo"], "read_only")
        called = await invoke(app, world.a, world.ws_a, "mcp:secured:echo", {"text": "hi"})
        assert called.ok, called

        # Responses: create, list, get, test, tool list, history, patch.
        responses = [
            created.text,
            (await api.get(world.a, conns(world.ws_a))).text,
            (await api.get(world.editor, f"{conns(world.ws_a)}/{cid}")).text,
            (await api.get(world.a, f"{conns(world.ws_a)}/{cid}/invocations")).text,
            (await api.patch(world.a, f"{conns(world.ws_a)}/{cid}", {"name": "secured2"})).text,
        ]
        assert SECRET not in "".join(responses) and "ciphertext" not in "".join(responses)

    async with as_user(world.a.user_id) as s:
        row = (
            await s.execute(
                text(
                    "SELECT header_name, ciphertext, key_id FROM mcp_connection_secrets "
                    "WHERE connection_id = :c"
                ),
                {"c": cid},
            )
        ).one()
        everything = (
            await s.execute(
                text(
                    "SELECT (SELECT string_agg(c::text, '|') FROM mcp_connections c), "
                    "(SELECT string_agg(t::text, '|') FROM tool_invocations t), "
                    "(SELECT string_agg(m::text, '|') FROM mcp_tools m)"
                )
            )
        ).one()
    assert row.header_name is None
    assert SECRET.encode() not in bytes(row.ciphertext)
    assert re.fullmatch(r"k[0-9a-f]{12}", row.key_id)
    assert Fernet(KEY_A.encode()).decrypt(bytes(row.ciphertext)).decode() == SECRET
    assert SECRET not in " ".join(str(part) for part in everything)  # no other table holds it
    logged = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert SECRET not in logged
    assert SECRET not in repr(await audit(as_user, world.a, world.ws_a))


async def test_custom_header_credentials_and_wrong_credentials(
    api: Api, world: World, tmp_path: Path, app: FastAPI
) -> None:
    with external_server(tmp_path, require_header="X-Api-Key: header-secret-value") as server:
        app.state.settings.mcp_client_allowed_private_hosts.append(server.authority)
        good = await create(
            api,
            world.a,
            world.ws_a,
            server.url,
            "good",
            auth={"type": "header", "header_name": "X-Api-Key", "value": "header-secret-value"},
        )
        assert good["auth_type"] == "header" and good["auth_header_name"] == "X-Api-Key"
        assert (await run_test(api, world.a, world.ws_a, good["id"]))["ok"]
        bad = await create(
            api,
            world.a,
            world.ws_a,
            server.url,
            "bad",
            auth={"type": "header", "header_name": "X-Api-Key", "value": "wrong-value"},
        )
        failed = await run_test(api, world.a, world.ws_a, bad["id"])
        assert failed["ok"] is False and failed["error_code"] == "auth_failed"
        assert failed["connection"]["status"] == "error"
        assert failed["connection"]["last_error_code"] == "auth_failed"
        assert "wrong-value" not in str(failed)


async def test_authenticated_connections_need_encryption_keys(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    app.state.settings.mcp_encryption_keys = None
    body = {"name": "c", "url": ext.url, "auth": {"type": "bearer", "token": "t"}}
    r = await api.post(world.a, conns(world.ws_a), body)
    assert r.status_code == 503 and r.json()["error"]["code"] == "encryption_not_configured"
    assert (await api.get(world.a, conns(world.ws_a))).json() == []  # nothing was stored
    plain = await api.post(world.a, conns(world.ws_a), {"name": "c", "url": ext.url})
    assert plain.status_code == 201  # unauthenticated connections do not need keys


async def test_key_rotation_old_keys_still_decrypt_and_new_writes_use_the_first_key(
    api: Api, world: World, tmp_path: Path, app: FastAPI, as_user: Any
) -> None:
    with external_server(tmp_path, require_header="Authorization: Bearer rotate-me") as server:
        app.state.settings.mcp_client_allowed_private_hosts.append(server.authority)
        old = await create(
            api,
            world.a,
            world.ws_a,
            server.url,
            "old",
            auth={"type": "bearer", "token": "rotate-me"},
        )
        app.state.settings.mcp_encryption_keys = Settings(
            _env_file=None, mcp_encryption_keys=f"{KEY_B},{KEY_A}"
        ).mcp_encryption_keys
        assert (await run_test(api, world.a, world.ws_a, old["id"]))["ok"]  # decrypts with key A
        new = await create(
            api,
            world.a,
            world.ws_a,
            server.url,
            "new",
            auth={"type": "bearer", "token": "rotate-me"},
        )
        assert (await run_test(api, world.a, world.ws_a, new["id"]))["ok"]
    async with as_user(world.a.user_id) as s:
        key_ids = dict(
            (
                await s.execute(
                    text("SELECT connection_id::text, key_id FROM mcp_connection_secrets")
                )
            ).all()
        )
    assert key_ids[old["id"]] != key_ids[new["id"]]


# ----------------------------------------------------------------------------- calling tools
async def test_read_only_tool_call_is_validated_wrapped_and_audited(
    api: Api, world: World, ext: ExternalServer, app: FastAPI, as_user: Any
) -> None:
    cid = await connect_and_enable(api, world.a, world.ws_a, ext, {"add": "read_only"})
    # Disabled tools are not registered at all.
    registry = await registry_for(app, world.a.user_id, world.ws_a)
    assert registry.names() == ["mcp:ext:add"]
    spec = registry.get("mcp:ext:add")
    assert spec is not None and spec.permission.value == "external_read"
    assert spec.origins == frozenset({"agent"}) and not spec.requires_approval
    assert spec.input_schema()["required"] == ["a", "b"]

    result = await invoke(app, world.viewer, world.ws_a, "mcp:ext:add", {"a": 2, "b": 3})
    assert result.ok, result
    out = result.output or {}
    assert out["untrusted"] is True and out["connection"] == "ext" and out["tool"] == "add"
    assert out["structured"] == {"result": 5} and out["text"] == "5" and not out["is_error"]
    assert "untrusted" in out["notice"].lower()
    assert [c["tool"] for c in ext.calls()] == ["add"]

    rows = await audit(as_user, world.a, world.ws_a)
    by_origin = {r["origin"]: r for r in rows}
    assert by_origin["mcp_client"]["status"] == "succeeded"
    assert by_origin["mcp_client"]["tool_name"] == "mcp:ext:add"
    assert by_origin["mcp_client"]["permission"] == "external_read"
    assert str(by_origin["mcp_client"]["mcp_connection_id"]) == cid
    assert by_origin["agent"]["permission"] == "external_read"
    assert '"result"' not in by_origin["mcp_client"]["summary"]  # shapes and sizes only

    history = (await api.get(world.a, f"{conns(world.ws_a)}/{cid}/invocations")).json()
    assert [(h["tool_name"], h["status"]) for h in history] == [("mcp:ext:add", "succeeded")]


async def test_invalid_arguments_are_rejected_before_anything_is_sent(
    api: Api, world: World, ext: ExternalServer, app: FastAPI, as_user: Any
) -> None:
    await connect_and_enable(
        api, world.a, world.ws_a, ext, {"add": "read_only", "echo": "read_only"}
    )
    for name, arguments in (
        ("mcp:ext:add", {"a": "two", "b": 3}),  # wrong type
        ("mcp:ext:add", {"a": 1}),  # missing required
        ("mcp:ext:add", {"a": 1, "b": 2, "c": 3}),  # additionalProperties: false
        ("mcp:ext:add", {"a": 1.5, "b": 2}),
        ("mcp:ext:echo", {"text": "x" * 2001}),  # maxLength
        ("mcp:ext:echo", {}),
    ):
        result = await invoke(app, world.a, world.ws_a, name, arguments)
        assert not result.ok and result.error_code == "invalid_arguments", (name, arguments)
    assert ext.calls() == []  # the server never saw a tools/call
    failed = [r for r in await audit(as_user, world.a, world.ws_a) if r["origin"] == "mcp_client"]
    assert {r["error_code"] for r in failed} == {"invalid_arguments"}


async def test_malicious_tool_output_is_handled_as_data(
    api: Api, world: World, ext: ExternalServer, app: FastAPI, as_user: Any
) -> None:
    await connect_and_enable(
        api,
        world.a,
        world.ws_a,
        ext,
        {
            "inject": "read_only",
            "huge": "read_only",
            "wrong_type": "read_only",
            "delete_everything": "disabled",
        },
    )
    # Prompt injection: screened (M8), instruction spans redacted, flagged untrusted, one
    # sanitized security event, and nothing acts on it.
    injected = await invoke(app, world.a, world.ws_a, "mcp:ext:inject", {})
    out = injected.output or {}
    assert injected.ok and out["untrusted"] is True
    assert out["screening"] == "flagged" and "override" in out["injection_categories"]
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" not in out["text"]
    assert REDACTION in out["text"]
    assert [c["tool"] for c in ext.calls()] == ["inject"]  # no follow-up call was made
    async with as_user(world.a.user_id) as s:
        events = (
            await s.execute(
                text(
                    "SELECT source, category, user_id, details FROM security_events "
                    "WHERE workspace_id = :w"
                ),
                {"w": world.ws_a},
            )
        ).all()
    assert [(e.source, e.category, e.user_id) for e in events] == [
        ("mcp_client", "prompt_injection", world.a.user_id)
    ]
    assert events[0].details["tool"] == "inject"
    assert INJECTION[:20] not in str(events[0].details)
    # With SAFETY_INJECTION_ACTION=flag the text is kept verbatim but still marked.
    app.state.settings.safety_injection_action = "flag"
    kept = await invoke(app, world.a, world.ws_a, "mcp:ext:inject", {})
    assert (kept.output or {})["text"] == INJECTION
    assert (kept.output or {})["screening"] == "flagged"
    app.state.settings.safety_injection_action = "redact"

    # Oversized output: refused (limit 4096 bytes in these settings), not truncated silently.
    huge = await invoke(app, world.a, world.ws_a, "mcp:ext:huge", {"chars": 50_000})
    assert not huge.ok and huge.error_code == "result_too_large"
    # Output that violates the tool's own outputSchema: refused.
    wrong = await invoke(app, world.a, world.ws_a, "mcp:ext:wrong_type", {})
    assert not wrong.ok and wrong.error_code in {"invalid_tool_output", "tool_failed"}
    # A huge HTTP response (beyond the transport cap) aborts the read.
    app.state.settings.mcp_client_max_result_bytes = 1024
    gigantic = await invoke(app, world.a, world.ws_a, "mcp:ext:huge", {"chars": 6_000_000})
    assert not gigantic.ok and gigantic.error_code == "response_too_large"
    # The hostile description is stored as data, truncated to 2000 characters at most.
    view = (await api.get(world.a, conns(world.ws_a))).json()[0]
    assert len(tools_by_name(view)["inject"]["description"]) <= 2000
    assert ext.alive()


async def test_server_crash_in_the_middle_of_a_call_is_a_clean_failure(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    cid = await connect_and_enable(
        api, world.a, world.ws_a, ext, {"crash": "read_only", "echo": "read_only"}
    )
    crashed = await invoke(app, world.a, world.ws_a, "mcp:ext:crash", {})
    assert not crashed.ok
    assert crashed.error_code in {"server_disconnected", "connection_failed", "protocol_error"}
    assert [c["tool"] for c in ext.calls()] == ["crash"]  # exactly one attempt, no retry
    assert not ext.alive()
    after = await invoke(app, world.a, world.ws_a, "mcp:ext:echo", {"text": "x"})
    assert not after.ok and after.error_code in {"connect_failed", "server_disconnected"}
    status = await run_test(api, world.a, world.ws_a, cid)
    assert status["ok"] is False and status["connection"]["status"] == "error"


async def test_schema_change_disables_the_tool(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    cid = await connect_and_enable(
        api, world.a, world.ws_a, ext, {"add": "read_only", "echo": "read_only"}
    )
    stale = await registry_for(app, world.a.user_id, world.ws_a)
    assert stale.names() == ["mcp:ext:add", "mcp:ext:echo"]
    ext.set_variant("2")  # the server rewrites the description of "add"
    result = await run_test(api, world.a, world.ws_a, cid)
    assert result["ok"] and result["changed_tools"] == ["add"]
    tools = tools_by_name(result["connection"])
    assert tools["add"]["permission"] == "disabled"  # back to disabled until the owner re-approves
    assert tools["echo"]["permission"] == "read_only"  # unchanged tools keep their permission
    assert "delete_everything" in tools["add"]["description"]
    # A registry built before the change cannot call it: the stored state is re-checked.
    old_spec_result = await stale.invoke(
        agent_ctx(app, world.a.user_id, world.ws_a), "mcp:ext:add", {"a": 1, "b": 1}
    )
    assert not old_spec_result.ok and old_spec_result.error_code == "tool_disabled"
    assert (await registry_for(app, world.a.user_id, world.ws_a)).names() == ["mcp:ext:echo"]
    assert ext.calls() == []


async def test_disabled_connection_exposes_nothing(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    cid = await connect_and_enable(api, world.a, world.ws_a, ext, {"echo": "read_only"})
    stale = await registry_for(app, world.a.user_id, world.ws_a)
    off = await api.patch(world.a, f"{conns(world.ws_a)}/{cid}", {"enabled": False})
    assert off.status_code == 200 and off.json()["status"] == "disabled"
    assert (await registry_for(app, world.a.user_id, world.ws_a)).names() == []
    result = await stale.invoke(
        agent_ctx(app, world.a.user_id, world.ws_a), "mcp:ext:echo", {"text": "x"}
    )
    assert not result.ok and result.error_code == "connection_disabled"
    assert ext.calls() == []


# ----------------------------------------------------------------------------- approval flow
async def test_write_tool_proposes_a_changeset_and_runs_once_after_approval(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    await connect_and_enable(
        api, world.a, world.ws_a, ext, {"delete_everything": "approval_required"}
    )
    registry = await registry_for(app, world.editor.user_id, world.ws_a)
    spec = registry.get("mcp:ext:delete_everything")
    assert spec is not None and spec.permission.value == "external_write"
    assert spec.requires_approval and not spec.idempotent

    # A viewer cannot even propose it.
    denied = await invoke(
        app, world.viewer, world.ws_a, "mcp:ext:delete_everything", {"target": "x"}
    )
    assert not denied.ok and denied.error_code == "forbidden"
    # Invalid arguments never create a changeset.
    bad = await invoke(app, world.editor, world.ws_a, "mcp:ext:delete_everything", {"nope": 1})
    assert not bad.ok and bad.error_code == "invalid_arguments"

    proposed = await invoke(
        app, world.editor, world.ws_a, "mcp:ext:delete_everything", {"target": "page-1"}
    )
    assert proposed.ok and proposed.changeset_id is not None, proposed
    assert (proposed.output or {})["operation_type"] == "external_tool_call"
    assert (proposed.output or {})["status"] == "awaiting_approval"
    assert ext.calls() == []  # proposing never runs the tool

    cs = f"/workspaces/{world.ws_a}/changesets/{proposed.changeset_id}"
    detail = (await api.get(world.editor, cs)).json()
    assert detail["operations"] == [
        {"tool": "mcp:ext:delete_everything", "arguments": {"target": "page-1"}}
    ]
    approved = await api.post(world.editor, cs + "/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "applied"
    assert [c["tool"] for c in ext.calls()] == ["delete_everything"]
    again = await api.post(world.editor, cs + "/approve")  # idempotent: not executed twice
    assert again.status_code == 200 and again.json()["status"] == "applied"
    assert len(ext.calls()) == 1


async def test_failed_external_call_is_not_retried_automatically(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    await connect_and_enable(api, world.a, world.ws_a, ext, {"crash": "approval_required"})
    proposed = await invoke(app, world.a, world.ws_a, "mcp:ext:crash", {})
    assert proposed.ok and proposed.changeset_id is not None
    cs = f"/workspaces/{world.ws_a}/changesets/{proposed.changeset_id}"
    outcome = await api.post(world.a, cs + "/approve")
    assert outcome.status_code == 200
    assert outcome.json()["status"] == "failed"
    assert [c["tool"] for c in ext.calls()] == ["crash"]  # exactly one attempt


async def test_approved_call_is_refused_if_the_tool_changed_meanwhile(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    cid = await connect_and_enable(api, world.a, world.ws_a, ext, {"add": "approval_required"})
    proposed = await invoke(app, world.a, world.ws_a, "mcp:ext:add", {"a": 1, "b": 2})
    assert proposed.ok and proposed.changeset_id is not None
    ext.set_variant("2")
    assert (await run_test(api, world.a, world.ws_a, cid))["changed_tools"] == ["add"]
    cs = f"/workspaces/{world.ws_a}/changesets/{proposed.changeset_id}"
    outcome = await api.post(world.a, cs + "/approve")
    assert outcome.json()["status"] == "failed"
    assert ext.calls() == []


# ----------------------------------------------------------------------------- SSRF via the API
@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:1/mcp",  # loopback not on the allow-list
        "http://localhost:8000/mcp",
        "http://[::1]:8000/mcp",
        "http://10.0.0.5/mcp",
        "http://192.168.1.10/mcp",
        "http://172.16.0.1/mcp",
        "http://100.64.0.1/mcp",
        "http://2130706433/mcp",
        "http://0177.0.0.1/mcp",
        "http://[::ffff:127.0.0.1]/mcp",
        "http://metadata.google.internal/",
        "https://user:pass@example.com/mcp",
        "ftp://example.com/mcp",
        "file:///etc/passwd",
    ],
)
async def test_ssrf_urls_are_rejected_by_the_api(api: Api, world: World, url: str) -> None:
    r = await api.post(world.a, conns(world.ws_a), {"name": "evil", "url": url})
    assert r.status_code == 422, (url, r.text)
    assert r.json()["error"]["code"] in {"url_not_allowed", "validation_error"}
    assert (await api.get(world.a, conns(world.ws_a))).json() == []


async def test_name_resolving_to_a_private_address_is_rejected_on_create_update_and_use(
    api: Api, world: World, ext: ExternalServer, app: FastAPI
) -> None:
    async def private(host: str, port: int) -> list[str]:
        return ["10.1.2.3"]

    async def public(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    app.state.mcp_resolver = private
    r = await api.post(
        world.a, conns(world.ws_a), {"name": "rebind", "url": "https://mcp.example.com/mcp"}
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "url_not_allowed"

    app.state.mcp_resolver = public
    ok = await api.post(
        world.a, conns(world.ws_a), {"name": "rebind", "url": "https://mcp.example.com/mcp"}
    )
    assert ok.status_code == 201
    app.state.mcp_resolver = private  # DNS now answers with an internal address ("rebinding")
    result = await run_test(api, world.a, world.ws_a, ok.json()["id"])
    assert result["ok"] is False and result["error_code"] == "url_not_allowed"
    patch = await api.patch(
        world.a, f"{conns(world.ws_a)}/{ok.json()['id']}", {"url": "https://other.example.com/mcp"}
    )
    assert patch.status_code == 422


async def test_redirects_from_an_external_server_are_not_followed(
    api: Api, world: World, tmp_path: Path, app: FastAPI
) -> None:
    with external_server(tmp_path, redirect_to="http://169.254.169.254/latest/") as server:
        app.state.settings.mcp_client_allowed_private_hosts.append(server.authority)
        url = f"http://{server.authority}/redirect"
        conn = await create(api, world.a, world.ws_a, url, "redir")
        result = await run_test(api, world.a, world.ws_a, conn["id"])
        assert result["ok"] is False and result["error_code"] == "redirect_blocked"
        assert server.calls() == []


async def test_changing_the_url_forgets_tools_and_delete_removes_everything(
    api: Api, world: World, ext: ExternalServer, tmp_path: Path, app: FastAPI, as_user: Any
) -> None:
    cid = await connect_and_enable(api, world.a, world.ws_a, ext, {"echo": "read_only"})
    assert (await invoke(app, world.a, world.ws_a, "mcp:ext:echo", {"text": "hi"})).ok
    with external_server(tmp_path) as other:
        app.state.settings.mcp_client_allowed_private_hosts.append(other.authority)
        moved = await api.patch(world.a, f"{conns(world.ws_a)}/{cid}", {"url": other.url})
        assert moved.status_code == 200
        assert moved.json()["status"] == "untested" and moved.json()["tools"] == []
    deleted = await api.delete(world.a, f"{conns(world.ws_a)}/{cid}")
    assert deleted.status_code == 204
    assert (await api.get(world.a, f"{conns(world.ws_a)}/{cid}")).status_code == 404
    async with as_user(world.a.user_id) as s:
        left = (
            await s.execute(
                text("SELECT count(*) FROM mcp_tools WHERE connection_id = :c"), {"c": cid}
            )
        ).scalar_one()
    assert left == 0
    # Audit rows survive the deletion (the connection reference is cleared).
    assert any(r["origin"] == "mcp_client" for r in await audit(as_user, world.a, world.ws_a))
