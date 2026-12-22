"""REAL restart test: SIGKILL the agent worker process mid-graph, start a new one, and check
that the run resumes from its checkpoint without re-running completed steps.

The worker is the real ``AgentWorkerSettings`` (``uv run arq ...``) with the test plugin
(scripted LLM + fake tools, see ``agent_worker_plugin``). Postgres, Redis, ARQ, the lease/
sweeper SQL and LangGraph's ``AsyncPostgresSaver`` are all real.
"""

# ruff: noqa: F811, ASYNC109, ASYNC240
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID

import pytest
from redis.asyncio import Redis

from devasya_api.agents.queue import AgentQueue
from devasya_api.agents.service import AgentApi, create_run
from tests.integration.agent_support import (
    AgentEnv,
    agent_env,  # noqa: F401
    redis_client,  # noqa: F401
    settings,  # noqa: F401
)
from tests.integration.agent_worker_plugin import key

pytestmark = pytest.mark.integration

API_DIR = Path(__file__).resolve().parents[2]
LEASE_SECONDS = 10


def start_worker(env: AgentEnv, page_id: str, run_id: UUID, log: Path) -> subprocess.Popen[bytes]:
    environment = {
        **os.environ,
        "APP_ENV": "test",
        "AGENT_TEST_PLUGIN": "tests.integration.agent_worker_plugin",
        "AGENT_TEST_PAGE_ID": page_id,
        "AGENT_TEST_GATE_RUN": str(run_id),
        "AGENT_QUEUE_NAME": env.settings.agent_queue_name,
        "AGENT_LEASE_SECONDS": str(LEASE_SECONDS),
        "AGENT_CONCURRENCY": "2",
        "LLM_PROVIDER": "disabled",
        "LLM_MODEL": "scripted-model",
        "LOG_FORMAT": "json",
        "PYTHONPATH": str(API_DIR),
        "SENTRY_DSN": "",
        "OTEL_EXPORTER_OTLP_ENDPOINT": "",
    }
    handle = log.open("ab")
    return subprocess.Popen(
        ["uv", "run", "arq", "devasya_api.workers.agent_settings.AgentWorkerSettings"],  # noqa: S607
        cwd=API_DIR,
        env=environment,
        stdout=handle,
        stderr=subprocess.STDOUT,
        start_new_session=True,  # own process group, so SIGKILL reaches arq itself
    )


def kill_hard(process: subprocess.Popen[bytes]) -> None:
    """SIGKILL the whole process group: no shutdown hooks, no lease release."""
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except ProcessLookupError:
        return
    process.wait(timeout=20)


async def wait_for(
    predicate: Callable[[], Awaitable[bool]], *, timeout: float, what: str, log: Path
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.25)
    tail = log.read_text(errors="replace")[-3000:] if log.exists() else ""
    raise AssertionError(f"timed out waiting for {what}\n--- worker log tail ---\n{tail}")


async def test_sigkill_mid_graph_then_new_worker_resumes_from_checkpoint(
    agent_env: AgentEnv, redis_client: Redis
) -> None:
    env = agent_env
    page_id = env.world.root_a["id"]
    queue = AgentQueue.from_redis(redis_client, env.settings.agent_queue_name)
    api = AgentApi(
        settings=env.settings,
        session_factory=env.app_sessions,
        queue=queue,
        limiter=None,
        llm_configured=True,
    )
    created = await create_run(
        api,
        user_id=env.world.a.user_id,
        workspace_id=env.world.ws_a,
        request="Run the three scripted steps",
    )
    run_id: UUID = created.run.id
    env.created.append(run_id)
    log = Path(tempfile.mkdtemp(prefix="agent-restart-")) / "worker.log"
    workers: list[subprocess.Popen[bytes]] = []
    try:
        # ---- worker 1: runs step one, then blocks inside the gate tool
        workers.append(start_worker(env, page_id, run_id, log))

        async def gate_entered() -> bool:
            return bool(await redis_client.exists(key(run_id, "entered")))

        await wait_for(gate_entered, timeout=90, what="worker 1 to reach the gate", log=log)
        row = await env.row(run_id)
        assert row["status"] == "running"
        assert row["attempts"] == 1
        assert await redis_client.get(key(run_id, "calls:mark_one")) == b"1"
        assert await redis_client.get(key(run_id, "calls:mark_three")) is None
        events_before = await env.types(run_id)
        assert events_before.count("plan") == 1

        # ---- SIGKILL: the lease is not released, the graph is mid-node
        kill_hard(workers[0])
        row = await env.row(run_id)
        assert row["status"] == "running"  # nobody finished or failed it
        assert row["lease_owner"] is not None  # still leased to the dead worker

        # open the gate for the resumed attempt, then start worker 2
        await redis_client.set(key(run_id, "open"), "1", ex=600)
        workers.append(start_worker(env, page_id, run_id, log))

        async def completed() -> bool:
            return bool((await env.row(run_id))["status"] == "completed")

        await wait_for(
            completed, timeout=LEASE_SECONDS + 90, what="worker 2 to complete the run", log=log
        )

        # ---- the checkpoint was used: completed steps did not run again
        final = await env.row(run_id)
        assert final["attempts"] == 2
        assert final["error_code"] is None
        assert await redis_client.get(key(run_id, "calls:mark_one")) == b"1"  # not re-run
        assert await redis_client.get(key(run_id, "calls:mark_three")) == b"1"
        # the node in flight when the worker died ran again, and only that node
        assert await redis_client.get(key(run_id, "calls:gate")) == b"2"
        types = await env.types(run_id)
        assert types.count("plan") == 1  # not re-planned
        assert types.count("step.started") == 3
        assert types[-1] == "status"
        # LLM calls: 1 plan + 3 tool selections + 1 summary; none repeated after the crash
        assert final["usage"]["llm_calls"] == 5
        assert final["usage"]["tool_calls"] == 3
        assert [s["status"] for s in final["plan"]] == ["done", "done", "done"]
        assert final["result"]["citations"] != [] or "S1" not in (final["summary"] or "")
        seqs = [seq for seq, _, _ in await env.events(run_id)]
        assert seqs == list(range(1, len(seqs) + 1))
    finally:
        for process in workers:
            kill_hard(process)
        await redis_client.delete(
            *[
                key(run_id, s)
                for s in ("entered", "open", "calls:mark_one", "calls:gate", "calls:mark_three")
            ]
        )
        await redis_client.delete(env.settings.agent_queue_name)
