"""M9 agent lifecycle fixes against real Postgres (ScriptedLLM + fake tools, real lease SQL).

* Waiting for approval does not count against the run deadline (audit bug C2).
* A run whose executed steps all failed is ``failed``/``all_steps_failed``, a mixed run is
  ``completed`` with ``outcome = "partial"`` (audit bug C3).
* Workers bound to a queue only claim, sweep and expire runs of that queue (audit S1).

Cancellation, duplicate delivery, worker restart and retry from a checkpoint keep their
existing coverage in test_agent_runtime.py and test_agent_restart.py.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text

from devasya_api.agents.jobs import AgentSweeper
from devasya_api.agents.service import retry_run
from devasya_api.agents.store import RunStore
from tests.integration.agent_support import (
    SEARCH_THEN_PROPOSE,
    AgentEnv,
    agent_env,  # noqa: F401
    script_for,
    settings,  # noqa: F401 - fixture override (LLM model configured)
)

pytestmark = pytest.mark.integration


def _script(env: AgentEnv, plan: list[dict[str, Any]], args: dict[str, Any] | None = None) -> None:
    env.llm.plan = plan
    env.llm.args = {**script_for(env.world), **(args or {})}


async def _worker_sql(env: AgentEnv, sql: str, run_id: UUID) -> None:
    async with env.worker_sessions() as s, s.begin():
        await s.execute(text(sql), {"r": run_id})


async def _queue_of(env: AgentEnv, run_id: UUID) -> str | None:
    async with env.worker_sessions() as s:
        value = (
            await s.execute(text("SELECT queue_name FROM agent_runs WHERE id = :r"), {"r": run_id})
        ).scalar_one()
    return None if value is None else str(value)


class _Recorder:
    def __init__(self) -> None:
        self.seen: list[UUID] = []

    async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
        self.seen.append(run_id)
        return True


# ------------------------------------------------------------------ delayed approval (C2)
async def test_approval_long_after_the_deadline_still_completes_the_run(
    agent_env: AgentEnv,
) -> None:
    env = agent_env
    _script(env, SEARCH_THEN_PROPOSE)
    run_id = await env.start(actor=env.world.editor)
    assert await env.execute(run_id) == "waiting_approval"
    # The user takes 10 minutes to decide; the original 300 s deadline is long gone.
    await _worker_sql(
        env,
        "UPDATE agent_runs SET waiting_since = now() - interval '10 minutes', "
        "deadline_at = now() - interval '7 minutes' WHERE id = :r",
        run_id,
    )
    await env.set_changesets(run_id, "applied", actor=env.world.editor)

    assert await env.execute(run_id) == "completed"
    row = await env.row(run_id)
    assert row["status"] == "completed"
    assert row["error_code"] is None
    assert "limit.reached" not in await env.types(run_id)


async def test_resumed_run_keeps_only_its_unused_time_but_at_least_the_minimum(
    agent_env: AgentEnv,
) -> None:
    env = agent_env
    _script(env, SEARCH_THEN_PROPOSE)
    run_id = await env.start(actor=env.world.editor)
    assert await env.execute(run_id) == "waiting_approval"
    # 200 s were left when the run started waiting; it waited 1 hour.
    await _worker_sql(
        env,
        "UPDATE agent_runs SET waiting_since = now() - interval '1 hour', "
        "deadline_at = now() - interval '1 hour' + interval '200 seconds' WHERE id = :r",
        run_id,
    )
    await env.set_changesets(run_id, "applied", actor=env.world.editor)
    store = env.store
    claimed = await store.claim(run_id, "test-owner", timeout_seconds=300)
    assert claimed is not None
    assert claimed.deadline_at is not None
    async with env.worker_sessions() as s:
        remaining = (
            await s.execute(
                text("SELECT extract(epoch FROM (:d - now()))"), {"d": claimed.deadline_at}
            )
        ).scalar_one()
    assert 190 <= float(remaining) <= 205  # the unused 200 s, not a fresh 300 s
    await _worker_sql(env, "UPDATE agent_runs SET lease_expires_at = now() WHERE id = :r", run_id)


async def test_run_that_times_out_while_working_still_fails(agent_env: AgentEnv) -> None:
    """The deadline still applies to the time the agent actually works."""
    env = agent_env
    _script(env, [{"title": "Slow", "tool": "slow_read"}], {"slow_read": {}})
    run_id = await env.start()
    await _worker_sql(
        env, "UPDATE agent_runs SET deadline_at = now() + interval '1 second' WHERE id = :r", run_id
    )
    assert await env.execute(run_id) == "failed"
    assert (await env.row(run_id))["error_code"] == "limit_timeout"


# ------------------------------------------------------------------ truthful outcome (C3)
async def test_run_whose_only_step_failed_is_failed(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Unsafe", "tool": "unsafe_read"}], {"unsafe_read": {}})
    run_id = await env.start()

    assert await env.execute(run_id) == "failed"
    row = await env.row(run_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "all_steps_failed"
    assert row["result"]["outcome"] == "failed"
    assert row["result"]["steps"] == {"done": 0, "failed": 1, "not_run": 0}
    assert row["summary"]  # the report is kept
    events = [(t, p) for _, t, p in await env.events(run_id)]
    errors = [p for t, p in events if t == "error"]
    assert errors
    assert errors[-1]["code"] == "all_steps_failed"
    assert errors[-1]["retryable"] is False
    assert errors[-1]["step_errors"] == ["busy"]
    assert ("status", {"status": "completed"}) not in events
    assert events[-1] == ("status", {"status": "failed"})


async def test_mixed_success_and_failure_is_a_partial_completion(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(
        env,
        [
            {"title": "Search", "tool": "search_workspace"},
            {"title": "Unsafe", "tool": "unsafe_read"},
        ],
        {"unsafe_read": {}},
    )
    run_id = await env.start()
    assert await env.execute(run_id) == "completed"
    row = await env.row(run_id)
    assert row["status"] == "completed"
    assert row["result"]["outcome"] == "partial"
    assert row["result"]["steps"] == {"done": 1, "failed": 1, "not_run": 0}


async def test_successful_run_reports_succeeded(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Search", "tool": "search_workspace"}])
    run_id = await env.start()
    assert await env.execute(run_id) == "completed"
    assert (await env.row(run_id))["result"]["outcome"] == "succeeded"


async def test_failed_step_with_a_pending_proposal_is_not_a_failed_run(
    agent_env: AgentEnv,
) -> None:
    """A proposal waiting for review is a result: the run waits instead of failing."""
    env = agent_env
    _script(
        env,
        [*SEARCH_THEN_PROPOSE, {"title": "Unsafe", "tool": "unsafe_read"}],
        {"unsafe_read": {}},
    )
    run_id = await env.start(actor=env.world.editor)
    assert await env.execute(run_id) == "waiting_approval"


async def test_duplicate_delivery_after_a_failed_outcome_is_a_noop(agent_env: AgentEnv) -> None:
    env = agent_env
    _script(env, [{"title": "Unsafe", "tool": "unsafe_read"}], {"unsafe_read": {}})
    run_id = await env.start()
    assert await env.execute(run_id) == "failed"
    before = await env.types(run_id)
    assert await env.execute(run_id) == "not_claimed"
    assert await env.types(run_id) == before
    assert env.tools.count("unsafe_read") == 1


# ------------------------------------------------------------------ queue isolation (S1)
def _scoped(env: AgentEnv, queue: str) -> RunStore:
    return RunStore(
        env.worker_sessions,
        lease_seconds=env.settings.agent_lease_seconds,
        approval_ttl_hours=env.settings.agent_approval_ttl_hours,
        queue_name=queue,
    )


async def test_new_runs_are_stamped_with_the_api_queue(agent_env: AgentEnv) -> None:
    env = agent_env
    run_id = await env.start()
    assert await _queue_of(env, run_id) == env.settings.agent_queue_name


async def test_worker_of_another_queue_never_claims_or_sweeps_the_run(
    agent_env: AgentEnv,
) -> None:
    env = agent_env
    run_id = await env.start()
    await asyncio.sleep(3.2)  # queued runs get a short grace period before the sweeper acts
    other = _scoped(env, "devasya:agents:someone-else")
    assert await other.claim(run_id, "intruder", timeout_seconds=300) is None
    recorder = _Recorder()
    await AgentSweeper(other, recorder, interval_seconds=1).sweep_once()  # type: ignore[arg-type]
    assert run_id not in recorder.seen

    own = _scoped(env, env.settings.agent_queue_name)
    recorder = _Recorder()
    await AgentSweeper(own, recorder, interval_seconds=1).sweep_once()  # type: ignore[arg-type]
    assert run_id in recorder.seen
    assert await own.claim(run_id, "owner", timeout_seconds=300) is not None
    await _worker_sql(env, "UPDATE agent_runs SET lease_expires_at = now() WHERE id = :r", run_id)


async def test_legacy_run_without_queue_is_not_resumed_automatically(
    agent_env: AgentEnv,
) -> None:
    env = agent_env
    run_id = await env.start()
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        await s.execute(
            text("UPDATE agent_runs SET queue_name = NULL WHERE id = :r"), {"r": run_id}
        )
    own = _scoped(env, env.settings.agent_queue_name)
    recorder = _Recorder()
    await AgentSweeper(own, recorder, interval_seconds=1).sweep_once()  # type: ignore[arg-type]
    assert run_id not in recorder.seen
    assert await own.claim(run_id, "owner", timeout_seconds=300) is None


async def test_user_retry_adopts_a_legacy_failed_run_into_the_api_queue(
    agent_env: AgentEnv,
) -> None:
    env = agent_env
    _script(env, [{"title": "Slow", "tool": "slow_read"}], {"slow_read": {}})
    run_id = await env.start()
    await _worker_sql(
        env, "UPDATE agent_runs SET deadline_at = now() + interval '1 second' WHERE id = :r", run_id
    )
    assert await env.execute(run_id) == "failed"
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        await s.execute(
            text("UPDATE agent_runs SET queue_name = NULL WHERE id = :r"), {"r": run_id}
        )
    await retry_run(env.api, env.world.a.user_id, env.world.ws_a, run_id)
    assert await _queue_of(env, run_id) == env.settings.agent_queue_name


async def test_stale_queued_runs_of_the_own_queue_expire(agent_env: AgentEnv) -> None:
    env = agent_env
    own_run = await env.start()
    foreign = await env.start(request="Another task")
    async with env.app_sessions() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(env.world.a.user_id)}
        )
        await s.execute(
            text("UPDATE agent_runs SET queue_name = 'devasya:agents:other' WHERE id = :r"),
            {"r": foreign},
        )

    def store(max_age_hours: int) -> RunStore:
        return RunStore(
            env.worker_sessions,
            lease_seconds=env.settings.agent_lease_seconds,
            approval_ttl_hours=env.settings.agent_approval_ttl_hours,
            queue_name=env.settings.agent_queue_name,
            queued_max_age_hours=max_age_hours,
        )

    # Within the policy window nothing expires.
    await AgentSweeper(store(24), _Recorder(), interval_seconds=1).sweep_once()  # type: ignore[arg-type]
    assert (await env.row(own_run))["status"] == "queued"
    # Past the window (0 h: every queued run is "too old"), only the own queue's run expires.
    await AgentSweeper(store(0), _Recorder(), interval_seconds=1).sweep_once()  # type: ignore[arg-type]
    row = await env.row(own_run)
    assert (row["status"], row["error_code"]) == ("failed", "expired")
    assert (await env.row(foreign))["status"] == "queued"
    assert ("status", {"status": "failed"}) in [(t, p) for _, t, p in await env.events(own_run)]
