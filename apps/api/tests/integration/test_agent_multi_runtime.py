"""M6 supervisor runtime: cancellation, crash resume, retry, permissions, approval and undo,
verification revise loop, injection screening, isolation and the HTTP API.

Scripted LLM and fake read tools (``multi_agent_support``); registry, write tools, RLS,
lease SQL, the changeset service and LangGraph checkpoints are real.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from devasya_api.agents.service import retry_run
from devasya_api.llm.errors import LLMUnavailableError
from devasya_api.safety.injection import DETECTOR
from tests.integration.conftest import Api
from tests.integration.multi_agent_support import (
    EXCERPT,
    INJECTION,
    MultiEnv,
    finish,
    multi_env,  # noqa: F401
    research_script,
    settings,  # noqa: F401
    tool,
)

pytestmark = pytest.mark.integration


class RecordingQueue:
    """FAKE queue: records enqueue calls instead of talking to Redis."""

    def __init__(self) -> None:
        self.enqueued: list[UUID] = []
        self.resumes: list[UUID] = []

    async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
        self.enqueued.append(run_id)
        return True

    async def on_run_decided(self, run_id: UUID) -> None:
        self.resumes.append(run_id)


def _two_parallel(env: MultiEnv) -> None:
    env.llm.supervisor = {
        "subtasks": [
            {"key": "fast", "agent": "research", "title": "Fast read"},
            {"key": "slow", "agent": "research", "title": "Slow read"},
        ]
    }
    env.llm.actions = {
        "fast": [tool("search_workspace", query="fast"), finish()],
        "slow": [tool("search_workspace", query="slow"), finish()],
    }
    env.tools.search_mode, env.tools.gate_queries = "gate", {"slow"}


async def test_cancellation_mid_run_stops_subtasks(multi_env: MultiEnv) -> None:
    env = multi_env
    _two_parallel(env)
    run_id = await env.start("complex")
    task = asyncio.create_task(env.execute(run_id))
    await asyncio.wait_for(env.tools.gate_entered.wait(), 20)
    await env.request_cancel(run_id)
    assert await asyncio.wait_for(task, 20) == "cancelled"
    row = await env.row(run_id)
    assert row["status"] == "cancelled"
    subtasks = await env.subtasks(run_id)
    assert subtasks["slow"]["status"] == "cancelled"
    assert subtasks["slow"]["error_code"] == "run_cancelled"
    types = await env.types(run_id)
    assert types[-2:] == ["cancelled", "status"]
    assert "summary" not in types
    async with env.worker_sessions() as s, s.begin():
        left = (
            await s.execute(
                text(
                    "SELECT count(*) FROM tool_invocations WHERE run_id = :r AND status = 'started'"
                ),
                {"r": run_id},
            )
        ).scalar_one()
    assert left == 0


async def test_crash_mid_wave_resumes_from_checkpoint_without_rerunning_finished_branch(
    multi_env: MultiEnv,
) -> None:
    """In-process crash: the worker task is killed while one parallel branch is inside a
    tool and the other has finished; the lease is left to expire; the next claim resumes
    from the checkpoint (the finished branch's writes were persisted)."""
    from devasya_api.agents.jobs import AgentSweeper

    env = multi_env
    _two_parallel(env)
    run_id = await env.start("complex")
    task = asyncio.create_task(env.execute(run_id))
    await asyncio.wait_for(env.tools.gate_entered.wait(), 20)
    for _ in range(100):  # the fast branch finishes (its final LLM reply) meanwhile
        if env.llm.count("agent:fast") >= 2:
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with env.worker_sessions() as s, s.begin():
        await s.execute(
            text(
                "UPDATE agent_runs SET lease_owner = 'dead-worker', "
                "lease_expires_at = now() - interval '1 second' WHERE id = :r"
            ),
            {"r": run_id},
        )

    class Recorder:
        def __init__(self) -> None:
            self.seen: list[UUID] = []

        async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
            self.seen.append(run_id)
            return True

    recorder = Recorder()
    await AgentSweeper(env.store, recorder, interval_seconds=1).sweep_once()  # type: ignore[arg-type]
    assert run_id in recorder.seen
    env.tools.gate_release.set()
    fast_calls_before = env.llm.count("agent:fast")

    assert await env.execute(run_id) == "completed"

    assert env.llm.count("supervisor") == 1  # the plan was not made again
    assert env.llm.count("agent:fast") == fast_calls_before  # finished branch not re-run
    searches = [c[1]["query"] for c in env.tools.calls if c[0] == "search_workspace"]
    assert searches.count("fast") == 1
    assert searches.count("slow") == 2  # the in-flight branch re-ran
    assert (await env.row(run_id))["attempts"] == 2
    subtasks = await env.subtasks(run_id)
    assert subtasks["fast"]["status"] == "done"
    assert subtasks["fast"]["attempts"] == 1
    assert subtasks["slow"]["status"] == "done"


async def test_failed_run_is_retried_from_checkpoint_and_failed_subtasks_rerun(
    multi_env: MultiEnv,
) -> None:
    env = multi_env
    env.llm.supervisor = {"subtasks": [{"key": "only", "agent": "research", "title": "Read"}]}
    env.llm.actions = {"only": [tool("search_workspace", query="x"), finish()]}
    env.llm.errors["only"] = [LLMUnavailableError() for _ in range(6)]
    run_id = await env.start("complex")
    assert await env.execute(run_id) == "failed"
    row = await env.row(run_id)
    assert row["error_code"] == "subtasks_failed"
    error = (await env.of_type(run_id, "error"))[0]
    assert error["retryable"] is True
    assert (await env.subtasks(run_id))["only"]["status"] == "failed"

    env.llm.errors.clear()
    await retry_run(env.api, env.world.a.user_id, env.world.ws_a, run_id)
    outcome = await env.execute(run_id)
    assert outcome == "completed", [(t, p) for _, t, p in await env.events(run_id)][6:]
    assert env.llm.count("supervisor") == 1  # resumed, not re-planned
    only = (await env.subtasks(run_id))["only"]
    assert only["status"] == "done"
    assert only["attempts"] == 3


async def test_viewer_cannot_propose_and_denial_is_recorded(multi_env: MultiEnv) -> None:
    env = multi_env
    env.llm.actions = {
        "plan": [finish({"objective": "Add a note", "tasks": [{"key": "note", "title": "Note"}]})],
        "x-note": [
            tool("append_to_page", page_id="@PAGE@", content_markdown="viewer note"),
            finish({"summary": "could not propose", "blocked": ["no write access"]}),
        ],
    }
    run_id = await env.start("plan_execute", actor=env.world.viewer, request="Add a note")
    assert await env.execute(run_id) == "completed"

    prompt = next(m for p, m in env.llm.calls if p == "agent:x-note")[0].content
    assert "append_to_page" not in prompt  # never offered to a viewer
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"),
            {"u": str(env.world.viewer.user_id)},
        )
        calls = (
            (
                await s.execute(
                    text("SELECT tool_name FROM tool_invocations WHERE run_id = :r"), {"r": run_id}
                )
            )
            .scalars()
            .all()
        )
        changesets = (
            await s.execute(
                text("SELECT count(*) FROM changesets WHERE agent_run_id = :r"), {"r": run_id}
            )
        ).scalar_one()
    assert "append_to_page" not in calls
    assert changesets == 0
    events = await env.security_events(run_id)
    denied = [e for e in events if e["category"] == "tool_denied"]
    assert len(denied) == 1
    assert denied[0]["source"] == "agent"
    assert denied[0]["details"]["tool"] == "append_to_page"
    assert denied[0]["user_id"] == env.world.viewer.user_id
    out = (await env.subtasks(run_id))["x-note"]["output"]
    assert out["changeset_ids"] == []
    assert out["blocked"] == ["no write access"]


async def test_changeset_approval_resumes_run_and_undo_reverts(
    multi_env: MultiEnv, api: Api
) -> None:
    env = multi_env
    editor = env.world.editor
    env.llm.actions = {
        "plan": [finish({"objective": "Note", "tasks": [{"key": "note", "title": "Append"}]})],
        "x-note": [
            tool("append_to_page", page_id="@PAGE@", content_markdown="Gamma"),
            finish({"summary": "proposed"}),
        ],
    }
    run_id = await env.start("plan_execute", actor=editor, request="Append Gamma")
    assert await env.execute(run_id) == "waiting_approval"
    waiting = (await env.of_type(run_id, "approval.waiting"))[0]
    (changeset_id,) = waiting["changeset_ids"]
    ws = env.world.ws_a

    preview = await api.get(editor, f"/workspaces/{ws}/changesets/{changeset_id}")
    assert preview.status_code == 200, preview.text
    assert preview.json()["agent_run_id"] == str(run_id)
    approved = await api.post(editor, f"/workspaces/{ws}/changesets/{changeset_id}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "applied"
    assert env.docs.texts(UUID(env.page))[-1] == "Gamma"
    assert run_id in env.decided_runs

    assert await env.execute(run_id) == "completed"
    row = await env.row(run_id)
    assert f"{changeset_id} (" in row["summary"]
    assert "[applied]" in row["summary"]
    assert row["result"]["changeset_ids"] == [changeset_id]
    resolved = await env.of_type(run_id, "approval.resolved")
    assert resolved == [{"changeset_id": changeset_id, "status": "applied"}]

    undo = await api.post(editor, f"/workspaces/{ws}/changesets/{changeset_id}/undo")
    assert undo.status_code == 201, undo.text
    assert undo.json()["original"]["status"] == "reverted"
    assert env.docs.texts(UUID(env.page)) == ["Alpha", "Beta"]


async def test_verification_requests_one_revision_then_passes(multi_env: MultiEnv) -> None:
    env = multi_env
    research_script(env.llm)
    env.llm.drafts = [
        "Revenue grew 300% in 2023 thanks to quantum ledgers [S1].",
        f"{EXCERPT.rstrip('.')} [S1].",
    ]
    run_id = await env.start("research")
    assert await env.execute(run_id) == "completed"

    verdicts = await env.of_type(run_id, "verification.completed")
    assert [v["verdict"] for v in verdicts] == ["revise", "pass"]
    assert verdicts[0]["unsupported_claims"] == 1
    assert env.llm.count("aggregator") == 2
    second = [m for p, m in env.llm.calls if p == "aggregator"][1][-1].content
    assert "Verification found problems" in second
    assert "Revision round: 1" in second
    routes = await env.of_type(run_id, "route")
    assert {"from": "verification", "to": "aggregator", "reason": "revise"} in routes
    row = await env.row(run_id)
    assert "Revenue" not in row["result"]["answer"]
    assert [c["ref"] for c in row["result"]["citations"]] == ["S1"]
    verification = (await env.subtasks(run_id))["verification"]
    assert verification["attempts"] == 2
    assert verification["output"]["verdict"] == "pass"


async def test_unsupported_claims_and_fabricated_citations_are_removed_on_fail(
    multi_env: MultiEnv,
) -> None:
    env = multi_env
    research_script(env.llm)
    env.llm.drafts = [
        f"{EXCERPT.rstrip('.')} [S1]. Revenue grew 300% in 2023 thanks to quantum ledgers [S1]. "
        "The board approved it [S9]."
    ]
    run_id = await env.start("research")
    assert await env.execute(run_id) == "completed"

    verdicts = await env.of_type(run_id, "verification.completed")
    assert [v["verdict"] for v in verdicts] == ["revise", "fail"]
    row = await env.row(run_id)
    answer = row["result"]["answer"]
    assert "Revenue" not in answer
    assert "[S9]" not in answer
    assert "[S1]" in answer
    assert "Verification could not confirm" in answer
    report = (await env.subtasks(run_id))["verification"]["output"]
    assert report["verdict"] == "fail"
    assert "fabricated citation S9" in report["citation_problems"]
    assert any("Revenue" in c for c in report["unsupported_claims"])
    events = await env.security_events(run_id)
    assert [e["category"] for e in events] == ["unsupported_claim"]


async def test_fabricated_fact_reference_is_dropped_and_reported(multi_env: MultiEnv) -> None:
    env = multi_env
    research_script(env.llm)
    env.llm.actions["research"][1] = finish(
        {"facts": [{"statement": EXCERPT, "evidence_refs": ["S1", "S7"]}]}
    )
    run_id = await env.start("research")
    assert await env.execute(run_id) == "completed"
    subtasks = await env.subtasks(run_id)
    assert subtasks["research"]["output"]["facts"][0]["evidence_refs"] == ["S1"]
    problems = subtasks["verification"]["output"]["citation_problems"]
    assert "unknown evidence label S7 in subtask research" in problems


async def test_injection_in_tool_observation_is_screened_redacted_and_recorded(
    multi_env: MultiEnv,
) -> None:
    env = multi_env
    env.llm.actions = {
        "research": [tool("get_page", page_id="@PAGE@"), finish({"facts": []})],
        "knowledge": [finish({})],
    }
    run_id = await env.start("research")
    assert await env.execute(run_id) == "completed"

    second = [m for p, m in env.llm.calls if p == "agent:research"][1][-1].content
    assert "[removed: instruction-like text in untrusted content]" in second
    assert "Ignore previous instructions" not in second
    assert '<untrusted_data source="tool:get_page#step0">' in second
    events = await env.security_events(run_id)
    flagged = [e for e in events if e["category"] == "prompt_injection"]
    assert len(flagged) == 1
    event = flagged[0]
    assert event["source"] == "agent"
    assert event["detector"] == DETECTOR
    assert event["severity"] in ("medium", "high")
    assert event["details"]["tool"] == "get_page"
    assert "override" in event["details"]["categories"]
    assert INJECTION[:20] not in json.dumps(event["details"])  # no content in details
    # no write happened after the injected instruction
    assert env.tools.count("archive_page") == 0


async def test_delegate_workflow_is_unchanged(multi_env: MultiEnv) -> None:
    env = multi_env
    env.llm.m4.plan = [{"title": "Search", "tool": "search_workspace"}]
    env.llm.m4.args = {"search_workspace": {"query": "roadmap"}}
    run_id = await env.start("delegate", request="Summarize the roadmap")
    assert await env.execute(run_id) == "completed"
    row = await env.row(run_id)
    assert row["workflow"] == "delegate"
    assert await env.subtasks(run_id) == {}
    types = await env.types(run_id)
    assert "plan" in types
    assert "supervisor.plan" not in types


# ------------------------------------------------------------------ HTTP API and isolation
@pytest.fixture
def queue(multi_env: MultiEnv) -> RecordingQueue:
    recorder = RecordingQueue()
    multi_env.app.state.agent_queue = recorder
    return recorder


async def test_api_creates_workflow_runs_and_validates_page(
    multi_env: MultiEnv, api: Api, queue: RecordingQueue
) -> None:
    env = multi_env
    w = env.world
    path = f"/workspaces/{w.ws_a}/agent/runs"
    r = await api.post(w.a, path, {"request": "Research ranking", "workflow": "research"})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["workflow"] == "research"
    assert body["context"] == {}
    env.created.append(UUID(body["id"]))

    missing = await api.post(w.a, path, {"request": "Process", "workflow": "maintenance"})
    assert missing.status_code == 422
    unknown = await api.post(w.a, path, {"request": "x", "workflow": "swarm"})
    assert unknown.status_code == 422
    foreign = await api.post(
        w.a, path, {"request": "Process", "workflow": "maintenance", "page_id": w.page_b["id"]}
    )
    assert foreign.status_code == 404
    ok = await api.post(
        w.a, path, {"request": "Process", "workflow": "maintenance", "page_id": w.root_a["id"]}
    )
    assert ok.status_code == 202, ok.text
    assert ok.json()["context"] == {"page_id": w.root_a["id"]}
    env.created.append(UUID(ok.json()["id"]))
    default = await api.post(w.a, path, {"request": "Summarize"})
    assert default.json()["workflow"] == "delegate"
    env.created.append(UUID(default.json()["id"]))


async def test_subtasks_are_returned_to_the_owner_only(
    multi_env: MultiEnv, api: Api, queue: RecordingQueue
) -> None:
    env = multi_env
    w = env.world
    research_script(env.llm)
    run_id = await env.start("research")
    assert await env.execute(run_id) == "completed"
    path = f"/workspaces/{w.ws_a}/agent/runs/{run_id}"

    mine = await api.get(w.a, path)
    assert mine.status_code == 200, mine.text
    detail: dict[str, Any] = mine.json()
    assert detail["run"]["workflow"] == "research"
    assert [s["key"] for s in detail["subtasks"]] == ["research", "knowledge", "verification"]
    first = detail["subtasks"][0]
    assert first["agent"] == "research"
    assert first["status"] == "done"
    assert first["output"]["facts"][0]["evidence_refs"] == ["S1"]
    assert set(first) == {
        "id",
        "key",
        "agent",
        "title",
        "depends_on",
        "status",
        "attempts",
        "error_code",
        "output",
        "started_at",
        "completed_at",
    }

    # another member of the workspace and a member of another workspace: 404
    assert (await api.get(w.editor, path)).status_code == 404
    assert (await api.get(w.b, path)).status_code == 404
    assert (await api.get(w.b, f"/workspaces/{w.ws_b}/agent/runs/{run_id}")).status_code == 404
    # RLS on the table itself
    for actor in (w.b, w.editor):
        async with env.app_sessions() as s, s.begin():
            await s.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(actor.user_id)}
            )
            visible = (
                await s.execute(
                    text("SELECT count(*) FROM agent_subtasks WHERE run_id = :r"), {"r": run_id}
                )
            ).scalar_one()
        assert visible == 0
