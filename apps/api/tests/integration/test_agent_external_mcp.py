# ruff: noqa: F811, PT018
"""Agent runs using external MCP tools (contract sections 1, 2 and 6).

Real: the agent runtime and graph, the registry with the external tool specs built for the run's
workspace, a real SDK MCP server in a subprocess (``tests/mcp_support/external_server.py``),
the SSRF-pinned client, RLS, the changeset approval API and the external executor. Fakes (see
``agent_support``): the scripted LLM and the base workspace tools.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from devasya_api.core.config import Settings
from tests.integration.agent_support import (
    AgentEnv,
    agent_env,  # noqa: F401
    make_settings,
)
from tests.integration.conftest import Api
from tests.integration.test_mcp_connections import KEY_A, connect_and_enable
from tests.mcp_support.external_server import INJECTION
from tests.mcp_support.process import ExternalServer, external_server

pytestmark = pytest.mark.integration


@pytest.fixture
def settings() -> Settings:
    return make_settings(
        mcp_encryption_keys=KEY_A,
        mcp_client_allow_http=True,
        mcp_client_timeout_seconds=5.0,
        mcp_client_max_result_bytes=4096,
    )


@pytest.fixture
def ext(tmp_path: Path, settings: Settings) -> Iterator[ExternalServer]:
    with external_server(tmp_path) as server:
        settings.mcp_client_allowed_private_hosts.append(server.authority)
        yield server


def plan_for(env: AgentEnv, tool: str, arguments: dict[str, Any]) -> None:
    env.llm.plan = [{"title": f"Use {tool}", "tool": tool}]
    env.llm.args = {tool: arguments}


async def changeset_rows(env: AgentEnv, run_id: UUID) -> list[dict[str, Any]]:
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"),
            {"u": str(env.world.editor.user_id)},
        )
        rows = await s.execute(
            text(
                "SELECT id, status, operation_type, operations, origin FROM changesets "
                "WHERE agent_run_id = :r ORDER BY created_at"
            ),
            {"r": run_id},
        )
        return [dict(r._mapping) for r in rows]


async def test_external_read_tool_runs_directly_and_its_output_is_untrusted_data(
    agent_env: AgentEnv, api: Api, ext: ExternalServer
) -> None:
    env = agent_env
    await connect_and_enable(
        api,
        env.world.a,
        env.world.ws_a,
        ext,
        {"inject": "read_only", "echo": "read_only", "slow": "disabled"},
    )
    env.llm.plan = [
        {"title": "Fetch the note", "tool": "mcp:ext:inject"},
        {"title": "Echo it", "tool": "mcp:ext:echo"},
    ]
    env.llm.args = {"mcp:ext:inject": {}, "mcp:ext:echo": {"text": "second step"}}
    run_id = await env.start(request="Fetch the external note")
    assert await env.execute(run_id) == "completed"

    # It ran, once, without approval, and nothing the output said was acted upon.
    assert [c["tool"] for c in ext.calls()] == ["inject", "echo"]  # only the planned calls
    assert await changeset_rows(env, run_id) == []
    row = await env.row(run_id)
    assert row["usage"]["external_calls"] == 2
    types = await env.types(run_id)
    assert "tool.completed" in types and "approval.waiting" not in types
    started = next(p for _, t, p in await env.events(run_id) if t == "tool.started")
    assert started["tool"] == "mcp:ext:inject" and started["permission"] == "external_read"

    # The hostile text reached the model only inside an untrusted data section.
    prompts = [m.content for phase, call in env.llm.calls for m in call if phase == "select"]
    carrying = [p for p in prompts if INJECTION in p]
    assert carrying
    for prompt in carrying:
        before = prompt[: prompt.index(INJECTION)]
        assert before.rfind("<untrusted_data") > before.rfind("</untrusted_data>")
    # Planner prompts list the enabled tool and do not list the disabled one.
    plan_prompt = "\n".join(
        m.content for phase, call in env.llm.calls if phase == "plan" for m in call
    )
    assert "mcp:ext:inject" in plan_prompt and "mcp:ext:slow" not in plan_prompt
    # Registry audit: the agent row and the mcp_client row.
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        origins = {
            r[0]
            for r in await s.execute(
                text("SELECT origin FROM tool_invocations WHERE run_id = :r"), {"r": run_id}
            )
        }
    assert origins == {"agent", "mcp_client"}


async def test_disabled_and_changed_tools_are_not_available_to_runs(
    agent_env: AgentEnv, api: Api, ext: ExternalServer
) -> None:
    env = agent_env
    await connect_and_enable(api, env.world.a, env.world.ws_a, ext, {"add": "read_only"})
    # A run in another workspace (Bob's) never sees this workspace's connection.
    env.llm.plan = [{"title": "Add", "tool": "mcp:ext:add"}]
    env.llm.args = {"mcp:ext:add": {"a": 1, "b": 2}}
    foreign = await env.start(actor=env.world.b, workspace_id=env.world.ws_b)
    assert await env.execute(foreign) == "failed"
    assert ext.calls() == []
    # In the right workspace the tool works until its schema changes on the server.
    ok = await env.start()
    assert await env.execute(ok) == "completed"
    assert [c["tool"] for c in ext.calls()] == ["add"]
    ext.set_variant("2")
    connections = (
        await api.get(env.world.a, f"/workspaces/{env.world.ws_a}/mcp/connections")
    ).json()
    retest = await api.post(
        env.world.a, f"/workspaces/{env.world.ws_a}/mcp/connections/{connections[0]['id']}/test"
    )
    assert retest.json()["changed_tools"] == ["add"]
    after = await env.start()
    assert await env.execute(after) == "failed"
    assert len(ext.calls()) == 1  # the changed tool was not called again


async def approve(api: Api, actor: Any, ws: UUID, changeset_id: UUID) -> dict[str, Any]:
    r = await api.post(actor, f"/workspaces/{ws}/changesets/{changeset_id}/approve")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_external_write_tool_waits_for_approval_and_runs_exactly_once(
    agent_env: AgentEnv, api: Api, ext: ExternalServer
) -> None:
    env = agent_env
    ws = env.world.ws_a
    await connect_and_enable(api, env.world.a, ws, ext, {"delete_everything": "approval_required"})
    plan_for(env, "mcp:ext:delete_everything", {"target": "page-1"})
    run_id = await env.start(actor=env.world.editor, request="Delete the old page externally")

    assert await env.execute(run_id) == "waiting_approval"
    assert ext.calls() == []  # proposing never calls the external server
    (cs,) = await changeset_rows(env, run_id)
    assert cs["operation_type"] == "external_tool_call" and cs["status"] == "awaiting_approval"
    assert cs["operations"] == [
        {"tool": "mcp:ext:delete_everything", "arguments": {"target": "page-1"}}
    ]
    types = await env.types(run_id)
    assert "changeset.proposed" in types and "approval.waiting" in types

    decided = await approve(api, env.world.editor, ws, cs["id"])
    assert decided["status"] == "applied"
    assert [c["tool"] for c in ext.calls()] == ["delete_everything"]
    again = await approve(api, env.world.editor, ws, cs["id"])  # idempotent
    assert again["status"] == "applied" and len(ext.calls()) == 1

    # The run resumes (the API's resume hook is not wired in this harness: do what it does).
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"),
            {"u": str(env.world.editor.user_id)},
        )
        await s.execute(
            text("UPDATE agent_runs SET resume_requested_at = now() WHERE id = :r"), {"r": run_id}
        )
    assert await env.execute(run_id) == "completed"
    assert len(ext.calls()) == 1  # resuming the run did not call the tool again
    assert "approval.resolved" in await env.types(run_id)


async def test_rejected_external_write_is_never_executed(
    agent_env: AgentEnv, api: Api, ext: ExternalServer
) -> None:
    env = agent_env
    ws = env.world.ws_a
    await connect_and_enable(api, env.world.a, ws, ext, {"delete_everything": "approval_required"})
    plan_for(env, "mcp:ext:delete_everything", {"target": "x"})
    run_id = await env.start(actor=env.world.editor)
    assert await env.execute(run_id) == "waiting_approval"
    (cs,) = await changeset_rows(env, run_id)
    rejected = await api.post(env.world.editor, f"/workspaces/{ws}/changesets/{cs['id']}/reject")
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    assert ext.calls() == []
    approve_after = await api.post(
        env.world.editor, f"/workspaces/{ws}/changesets/{cs['id']}/approve"
    )
    assert approve_after.status_code == 409
    assert ext.calls() == []


async def test_a_failing_external_write_is_recorded_and_never_retried(
    agent_env: AgentEnv, api: Api, ext: ExternalServer
) -> None:
    env = agent_env
    ws = env.world.ws_a
    await connect_and_enable(api, env.world.a, ws, ext, {"crash": "approval_required"})
    plan_for(env, "mcp:ext:crash", {})
    run_id = await env.start(actor=env.world.editor)
    assert await env.execute(run_id) == "waiting_approval"
    (cs,) = await changeset_rows(env, run_id)
    decided = await approve(api, env.world.editor, ws, cs["id"])
    assert decided["status"] == "failed"
    assert [c["tool"] for c in ext.calls()] == ["crash"]  # one attempt, then the server died
    # Resuming the run does not retry it either.
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"),
            {"u": str(env.world.editor.user_id)},
        )
        await s.execute(
            text("UPDATE agent_runs SET resume_requested_at = now() WHERE id = :r"), {"r": run_id}
        )
    await env.execute(run_id)
    assert len(ext.calls()) == 1
    assert re.fullmatch(r"[a-z_]+", decided["error_code"] or "x")


async def test_viewers_cannot_trigger_external_writes_through_an_agent(
    agent_env: AgentEnv, api: Api, ext: ExternalServer
) -> None:
    env = agent_env
    await connect_and_enable(
        api, env.world.a, env.world.ws_a, ext, {"delete_everything": "approval_required"}
    )
    plan_for(env, "mcp:ext:delete_everything", {"target": "x"})
    run_id = await env.start(actor=env.world.viewer)
    outcome = await env.execute(run_id)
    assert outcome != "waiting_approval"
    assert ext.calls() == []
    assert await changeset_rows(env, run_id) == []
