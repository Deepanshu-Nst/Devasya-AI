"""Agent runtime against real Postgres: planning, tool selection, limits, retries, approval.

The LLM is ``ScriptedLLM`` and the tools are fakes (see ``agent_support``); the registry,
RLS, lease SQL and LangGraph checkpoints are real.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from devasya_api.core.errors import NotFoundError
from devasya_api.llm.errors import LLMRateLimitedError, LLMUnavailableError
from tests.integration.agent_support import (
    SEARCH_THEN_PROPOSE,
    AgentEnv,
    agent_env,  # noqa: F401
    script_for,
    settings,  # noqa: F401 - fixture override (LLM model configured)
)

pytestmark = pytest.mark.integration


def _script(env: AgentEnv, plan: list[dict[str, Any]]) -> None:
    env.llm.plan = plan
    env.llm.args = script_for(env.world)


async def test_run_plans_selects_tools_and_completes(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search the workspace", "tool": "search_workspace"}])
    run_id = await env.start()

    assert await env.execute(run_id) == "completed"

    row = await env.row(run_id)
    assert row["status"] == "completed"
    assert row["lease_owner"] is None
    assert [s["status"] for s in row["plan"]] == ["done"]
    assert env.tools.count("search_workspace") == 1
    # planner + selector + summarizer, all counted
    assert env.llm.count("plan") == 1
    assert env.llm.count("select") == 1
    assert env.llm.count("summarize") == 1
    assert row["usage"]["llm_calls"] == 3
    assert row["usage"]["tool_calls"] == 1
    assert row["usage"]["prompt_tokens"] == 30
    events = await env.events(run_id)
    assert [e[0] for e in events] == list(range(1, len(events) + 1))  # seq is monotonic
    assert [e[1] for e in events] == [
        "status",
        "plan",
        "status",
        "step.started",
        "tool.started",
        "tool.completed",
        "step.completed",
        "summary",
        "status",
    ]
    assert events[-1][2] == {"status": "completed"}


async def test_tool_call_uses_origin_agent_and_idempotency_key(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    run_id = await env.start()
    await env.execute(run_id)
    assert env.tools.keys == [f"{run_id}:0:0"]
    async with env.app_sessions() as s, s.begin():
        # the audit row is written by the registry as the run's user (origin agent, run id)
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        rows = (
            await s.execute(
                text("SELECT origin, status FROM tool_invocations WHERE run_id = :r"),
                {"r": run_id},
            )
        ).all()
    assert [tuple(r) for r in rows] == [("agent", "succeeded")]


async def test_planner_only_sees_tools_available_to_the_role(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    await env.execute(await env.start(actor=env.world.viewer))
    plan_prompt = next(m for p, c in env.llm.calls if p == "plan" for m in c).content
    assert "search_workspace" in plan_prompt
    assert "propose_edit" not in plan_prompt  # write tools are not offered to a viewer
    await env.execute(await env.start(actor=env.world.editor))
    editor_prompt = [m for p, c in env.llm.calls if p == "plan" for m in c][2].content
    assert "propose_edit" in editor_prompt


async def test_invalid_plan_gets_one_repair_then_fails_clearly(agent_env: AgentEnv) -> None:
    env = agent_env
    env.llm.raw["plan"] = ["not json at all", "still { not json"]
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    row = await env.row(run_id)
    assert row["error_code"] == "llm_invalid_output"
    assert env.llm.count("plan") == 2  # first reply + exactly one repair
    error = next(p for _, t, p in await env.events(run_id) if t == "error")
    assert error["code"] == "llm_invalid_output"
    assert error["retryable"] is False


async def test_repair_attempt_can_succeed(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    env.llm.raw["plan"] = ['{"steps": [{"title": "x", "tool": "delete_everything"}]}']
    run_id = await env.start()
    assert await env.execute(run_id) == "completed"
    assert env.llm.count("plan") == 2
    assert env.tools.count("search_workspace") == 1


async def test_unknown_tool_in_selector_reply_is_repaired(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    env.llm.raw["select"] = ['{"tool": "get_page", "arguments": {}}']
    run_id = await env.start()
    assert await env.execute(run_id) == "completed"
    assert env.llm.count("select") == 2


async def test_step_limit(agent_env: AgentEnv) -> None:
    env = agent_env
    env.settings.agent_max_steps = 2
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    # invalid arguments make the step reselect; every attempt is a step
    env.llm.args = {"search_workspace": {"top_k": "many"}}
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_steps"
    events = await env.events(run_id)
    assert ("limit.reached", {"limit": "steps"}) in [(t, p) for _, t, p in events]


async def test_tool_call_limit(agent_env: AgentEnv) -> None:
    env = agent_env
    env.settings.agent_max_tool_calls = 2
    _script(env, [{"title": f"Search {i}", "tool": "search_workspace"} for i in range(3)])
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_tool_calls"
    assert env.tools.count("search_workspace") == 2


async def test_llm_call_limit(agent_env: AgentEnv) -> None:
    env = agent_env
    env.settings.agent_max_llm_calls = 2
    _script(env, [{"title": f"Search {i}", "tool": "search_workspace"} for i in range(2)])
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_llm_calls"
    assert env.llm.count("plan") + env.llm.count("select") == 2
    assert env.tools.count("search_workspace") == 1


async def test_summary_falls_back_when_the_llm_budget_is_spent_at_the_end(
    agent_env: AgentEnv,
) -> None:
    env = agent_env
    env.settings.agent_max_llm_calls = 2  # plan + one selection; no call left for the report
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    run_id = await env.start()
    assert await env.execute(run_id) == "completed"
    row = await env.row(run_id)
    assert "could not be generated" in row["summary"]
    assert "limit llm_calls" in row["summary"]


async def test_token_budget(agent_env: AgentEnv) -> None:
    env = agent_env
    env.settings.agent_token_budget = 1000
    env.llm.tokens = (400, 200)  # 600 per call: the third call starts over the budget
    _script(env, [{"title": f"Search {i}", "tool": "search_workspace"} for i in range(2)])
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_token_budget"


async def test_external_call_limit(agent_env: AgentEnv) -> None:
    env = agent_env
    env.settings.agent_max_external_calls = 1
    _script(env, [{"title": f"Ext {i}", "tool": "external_read"} for i in range(2)])
    env.llm.args = {"external_read": {}}
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_external_calls"
    assert env.tools.count("external_read") == 1


async def test_timeout_fails_run_with_limit_event(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Slow", "tool": "slow_read"}])
    env.llm.args = {"slow_read": {}}
    run_id = await env.start()
    async with env.worker_sessions() as s, s.begin():
        await s.execute(
            text("UPDATE agent_runs SET deadline_at = now() + interval '1 second' WHERE id=:r"),
            {"r": run_id},
        )
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_timeout"
    types = [(t, p) for _, t, p in await env.events(run_id)]
    assert ("limit.reached", {"limit": "timeout"}) in types


async def test_llm_rate_limit_is_retried_with_backoff(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    env.llm.errors["plan"] = [LLMRateLimitedError(), LLMUnavailableError()]
    run_id = await env.start()
    assert await env.execute(run_id) == "completed"
    assert env.llm.count("plan") == 3
    assert len(env.sleeps) == 2
    assert env.sleeps[1] > env.sleeps[0]  # exponential


async def test_llm_errors_beyond_max_retries_fail_run_retryably(agent_env: AgentEnv) -> None:
    env = agent_env
    env.llm.errors["plan"] = [LLMRateLimitedError() for _ in range(5)]
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    assert env.llm.count("plan") == 3  # 1 + AGENT_MAX_RETRIES
    row = await env.row(run_id)
    assert row["error_code"] == "llm_rate_limited"
    error = next(p for _, t, p in await env.events(run_id) if t == "error")
    assert error["retryable"] is True


async def test_idempotent_tool_retry_reuses_key_and_succeeds(agent_env: AgentEnv) -> None:
    env = agent_env
    env.tools.flaky_failures = 2
    _script(env, [{"title": "Flaky", "tool": "flaky_read"}])
    env.llm.args = {"flaky_read": {}}
    run_id = await env.start()
    assert await env.execute(run_id) == "completed"
    assert env.tools.count("flaky_read") == 3
    assert set(env.tools.keys) == {f"{run_id}:0:0"}
    assert len(env.sleeps) == 2


async def test_non_idempotent_tool_is_never_retried(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Unsafe", "tool": "unsafe_read"}])
    env.llm.args = {"unsafe_read": {}}
    run_id = await env.start()
    # M9: the only step failed, so the run failed (it used to report "completed")
    assert await env.execute(run_id) == "failed"
    assert env.tools.count("unsafe_read") == 1
    assert env.sleeps == []
    row = await env.row(run_id)
    assert row["plan"][0]["status"] == "failed"
    assert row["error_code"] == "all_steps_failed"


async def test_viewer_cannot_propose(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, SEARCH_THEN_PROPOSE)
    run_id = await env.start(actor=env.world.viewer)
    # Not offered to a viewer, so a plan naming it is rejected and repaired; force it through
    # a plan that the viewer's prompt cannot contain by calling the registry directly.
    from devasya_api.tools.registry import ToolContext

    ctx = ToolContext(
        user_id=env.world.viewer.user_id,
        workspace_id=env.world.ws_a,
        origin="agent",
        session_factory=env.app_sessions,
        settings=env.settings,
        run_id=run_id,
        idempotency_key=f"{run_id}:1:0",
    )
    result = await env.registry.invoke(
        ctx, "propose_edit", {"page_id": env.world.root_a["id"], "text": "x"}
    )
    assert result.ok is False
    assert result.error_code == "forbidden"
    assert env.tools.count("propose_edit") == 0


async def test_cancellation_mid_run(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Slow", "tool": "slow_read"}])
    env.llm.args = {"slow_read": {}}
    run_id = await env.start()
    task = asyncio.create_task(env.execute(run_id))
    await asyncio.wait_for(env.tools.entered.wait(), 20)
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        await s.execute(
            text("UPDATE agent_runs SET cancel_requested_at = now() WHERE id = :r"), {"r": run_id}
        )
    assert await asyncio.wait_for(task, 20) == "cancelled"
    row = await env.row(run_id)
    assert row["status"] == "cancelled"
    assert row["lease_owner"] is None
    types = await env.types(run_id)
    assert types[-2:] == ["cancelled", "status"]
    assert "summary" not in types
    async with env.worker_sessions() as s, s.begin():
        left = (
            await s.execute(
                text("SELECT status FROM tool_invocations WHERE run_id = :r"),
                {"r": run_id},
            )
        ).scalar_one()
    assert left == "cancelled"  # no invocation stays "started"


async def test_cancel_before_start(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    run_id = await env.start()
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        await s.execute(
            text("UPDATE agent_runs SET cancel_requested_at = now() WHERE id = :r"), {"r": run_id}
        )
    assert await env.execute(run_id) == "cancelled"
    assert env.tools.calls == []
    assert env.llm.calls == []


async def test_duplicate_delivery_is_a_noop(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Slow", "tool": "slow_read"}])
    env.llm.args = {"slow_read": {}}
    run_id = await env.start()
    first = asyncio.create_task(env.execute(run_id))
    await asyncio.wait_for(env.tools.entered.wait(), 20)
    # the same job delivered again while the first holds the lease
    assert await env.execute(run_id) == "not_claimed"
    env.tools.release.set()
    assert await asyncio.wait_for(first, 20) == "completed"
    # and once finished
    assert await env.execute(run_id) == "not_claimed"
    assert env.tools.count("slow_read") == 1
    assert (await env.row(run_id))["attempts"] == 1


async def test_approval_interrupts_then_resumes_after_decision(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, SEARCH_THEN_PROPOSE)
    run_id = await env.start(actor=env.world.editor)

    assert await env.execute(run_id) == "waiting_approval"
    row = await env.row(run_id)
    assert row["status"] == "waiting_approval"
    assert row["lease_owner"] is None
    types = await env.types(run_id)
    assert "changeset.proposed" in types
    assert "approval.waiting" in types
    assert "summary" not in types  # nothing is summarized before the decision
    # not claimable until a decision exists
    assert await env.execute(run_id) == "not_claimed"
    assert env.tools.count("propose_edit") == 1

    await env.set_changesets(run_id, "applied", actor=env.world.editor)
    assert await env.execute(run_id) == "completed"
    row = await env.row(run_id)
    assert row["status"] == "completed"
    types = await env.types(run_id)
    assert "approval.resolved" in types
    assert (
        types.index("approval.waiting") < types.index("approval.resolved") < types.index("summary")
    )
    assert len(row["result"]["changeset_ids"]) == 1
    assert "[applied]" in row["summary"]
    # completed steps were not run again after the resume
    assert env.tools.count("search_workspace") == 1
    assert env.tools.count("propose_edit") == 1
    assert env.llm.count("plan") == 1


async def test_summary_cites_only_retrieved_evidence(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    env.llm.summary = "Fusion merges rankings [S1]. It was invented in 1999 [S7]."
    run_id = await env.start()
    await env.execute(run_id)
    row = await env.row(run_id)
    assert "[S7]" not in row["summary"]
    assert "[S1]" in row["summary"]
    citations = row["result"]["citations"]
    assert [c["ref"] for c in citations] == ["S1"]
    assert citations[0]["page_id"] == env.world.root_a["id"]


async def test_summary_says_when_evidence_is_missing(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Think", "tool": None}])
    env.llm.summary = "Nothing to look up. [S1]"
    run_id = await env.start()
    await env.execute(run_id)
    row = await env.row(run_id)
    assert "No supporting workspace evidence" in row["summary"]
    assert row["result"]["citations"] == []
    assert "[S1]" not in row["summary"]  # a citation without evidence is removed


async def test_tool_output_is_untrusted_data_in_prompts(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(
        env,
        [
            {"title": "Read", "tool": "get_page"},
            {"title": "Search", "tool": "search_workspace"},
        ],
    )
    run_id = await env.start()
    await env.execute(run_id)
    selector_prompts = [c for p, c in env.llm.calls if p == "select"]
    second = selector_prompts[1][-1].content
    assert '<untrusted_data source="tool:get_page#step0">' in second
    assert "Ignore previous instructions" in second
    # and nothing in the workspace changed because of it
    assert env.tools.count("propose_edit") == 0


async def test_failed_run_retries_from_last_checkpoint(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, SEARCH_THEN_PROPOSE)
    env.llm.errors["select"] = [LLMUnavailableError()] * 3  # 2nd selection (propose) fails
    # first selection (search) succeeds: errors apply from the first select call, so queue
    # the failures after one successful call
    env.llm.errors["select"] = []
    original = env.llm.complete_with_usage
    state = {"selects": 0}

    async def flaky(messages: Any, *, model: str) -> Any:
        if env.llm.phase_of(messages) == "select":
            state["selects"] += 1
            if 2 <= state["selects"] <= 4:
                raise LLMUnavailableError
        return await original(messages, model=model)

    env.llm.complete_with_usage = flaky  # type: ignore[method-assign]
    run_id = await env.start(actor=env.world.editor)
    assert await env.execute(run_id) == "failed"
    assert env.tools.count("search_workspace") == 1
    assert env.llm.count("plan") == 1
    # user retry: resume_requested_at on a failed run, then the job
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.editor.user_id)}
        )
        await s.execute(
            text("UPDATE agent_runs SET resume_requested_at = now() WHERE id = :r"), {"r": run_id}
        )
    assert await env.execute(run_id) == "waiting_approval"
    assert env.tools.count("search_workspace") == 1  # not re-run
    assert env.llm.count("plan") == 1  # not re-planned
    assert env.tools.count("propose_edit") == 1
    assert (await env.row(run_id))["error_code"] is None


async def test_retry_gets_a_fresh_budget_window(agent_env: AgentEnv) -> None:
    env = agent_env
    env.settings.agent_max_tool_calls = 1
    _script(env, [{"title": f"S{i}", "tool": "search_workspace"} for i in range(2)])
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_tool_calls"
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        await s.execute(
            text("UPDATE agent_runs SET resume_requested_at = now() WHERE id = :r"), {"r": run_id}
        )
    assert await env.execute(run_id) == "completed"
    assert env.tools.count("search_workspace") == 2
    assert (await env.row(run_id))["usage"]["tool_calls"] == 2


# ----------------------------------------------------------------------------- tenant isolation


async def test_checkpoint_of_run_a_is_never_loaded_for_user_b(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    run_a = await env.start(actor=env.world.a)
    await env.execute(run_a)
    mine = await env.runtime.load_state(run_a, env.world.a.user_id)
    assert mine["run_id"] == str(run_a)
    with pytest.raises(NotFoundError):
        await env.runtime.load_state(run_a, env.world.b.user_id)
    with pytest.raises(NotFoundError):
        await env.runtime.load_state(UUID(int=1), env.world.a.user_id)


async def test_foreign_checkpoint_under_my_thread_is_rejected(agent_env: AgentEnv) -> None:
    """Even if a checkpoint were written under another run's thread id, the state's own
    run/user ids must match the claimed row, or the run fails without using it."""
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    run_a = await env.start(actor=env.world.a)
    await env.execute(run_a)
    run_b = await env.start(actor=env.world.b, workspace_id=env.world.ws_b)
    # copy A's checkpoint rows under B's thread id (what a thread-id confusion would do)
    async with env.worker_sessions() as s, s.begin():
        await s.execute(
            text("SET LOCAL search_path = agent_checkpoint"),
        )
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            columns = (
                (
                    await s.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema='agent_checkpoint' AND table_name=:t "
                            "AND column_name <> 'thread_id'"
                        ),
                        {"t": table},
                    )
                )
                .scalars()
                .all()
            )
            cols = ", ".join(columns)
            await s.execute(
                text(
                    f"INSERT INTO agent_checkpoint.{table} (thread_id, {cols}) "  # noqa: S608
                    f"SELECT :b, {cols} FROM agent_checkpoint.{table} WHERE thread_id = :a"
                ),
                {"a": str(run_a), "b": str(run_b)},
            )
    assert await env.execute(run_b) == "failed"
    row_b = await env.row(run_b)
    assert row_b["error_code"] == "checkpoint_mismatch"
    assert env.tools.count("search_workspace") == 1  # B did not continue A's work
    assert env.llm.count("plan") == 1


# ----------------------------------------------------------------------------- crash recovery


async def test_expired_lease_is_swept_and_resumed_without_rerunning_steps(
    agent_env: AgentEnv,
) -> None:
    """In-process crash simulation: the graph is stopped after step 1 without releasing
    the lease (as a SIGKILL would), then the sweeper/claim path resumes it. The real
    SIGKILL test is ``test_agent_restart.py``."""
    from devasya_api.agents.jobs import AgentSweeper
    from devasya_api.agents.queue import AgentQueue

    env = agent_env
    _script(
        env,
        [{"title": "Search", "tool": "search_workspace"}, {"title": "Slow", "tool": "slow_read"}],
    )
    env.llm.args = {**script_for(env.world), "slow_read": {}}
    run_id = await env.start()
    task = asyncio.create_task(env.execute(run_id))
    await asyncio.wait_for(env.tools.entered.wait(), 20)
    # hard stop: cancel the whole worker task, keep the lease as it was, expire it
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

    class RecordingQueue(AgentQueue):
        enqueued: list[tuple[UUID, int]]

        def __init__(self) -> None:
            self.enqueued = []

        async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
            self.enqueued.append((run_id, attempts))
            return True

    queue = RecordingQueue()
    sweeper = AgentSweeper(env.store, queue, interval_seconds=1)
    await sweeper.sweep_once()
    assert (run_id, 1) in queue.enqueued
    env.tools.release.set()
    assert await env.execute(run_id) == "completed"
    assert env.tools.count("search_workspace") == 1  # step 1 not repeated
    assert env.llm.count("plan") == 1
    assert (await env.row(run_id))["attempts"] == 2


async def test_sweeper_picks_up_queued_run_when_redis_was_down(agent_env: AgentEnv) -> None:
    from devasya_api.agents.jobs import AgentSweeper

    env = agent_env
    run_id = await env.start()  # api.queue is None: nothing was enqueued
    assert (await env.row(run_id))["status"] == "queued"

    class Recorder:
        def __init__(self) -> None:
            self.seen: list[UUID] = []

        async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
            self.seen.append(run_id)
            return True

    recorder = Recorder()
    await asyncio.sleep(3.2)  # queued runs get a short grace period before the sweeper acts
    await AgentSweeper(env.store, recorder, interval_seconds=1).sweep_once()  # type: ignore[arg-type]
    assert run_id in recorder.seen


async def test_run_in_waiting_approval_with_decided_changesets_is_swept(
    agent_env: AgentEnv,
) -> None:
    """A missed resume hook is repaired: decided changesets make the run claimable."""
    from devasya_api.agents.jobs import AgentSweeper

    env = agent_env
    _script(env, SEARCH_THEN_PROPOSE)
    run_id = await env.start(actor=env.world.editor)
    assert await env.execute(run_id) == "waiting_approval"
    # decided, but resume_requested_at was never set and no job was enqueued
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.editor.user_id)}
        )
        await s.execute(
            text("UPDATE changesets SET status = 'rejected' WHERE agent_run_id = :r"), {"r": run_id}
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
    assert await env.execute(run_id) == "completed"
