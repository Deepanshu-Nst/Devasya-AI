"""Agent runs HTTP API: creation, idempotency, isolation, SSE, cancel, retry, errors.

Runs are executed by the in-process ``AgentRuntime`` with the scripted LLM and fake tools
(see ``agent_support``); the API, auth, RLS, Redis rate limit and queue are real.
"""

# ruff: noqa: F811, PT018
from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from redis.asyncio import Redis

from devasya_api.agents.queue import AgentQueue
from devasya_api.agents.ratelimit import AgentRateLimiter
from tests.integration.agent_support import (
    SEARCH_THEN_PROPOSE,
    AgentEnv,
    ScriptedLLM,
    agent_env,  # noqa: F401
    script_for,
    settings,  # noqa: F401
)
from tests.integration.conftest import Actor, Api, World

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


@pytest.fixture
def queue(app: FastAPI, agent_env: AgentEnv) -> RecordingQueue:
    recorder = RecordingQueue()
    app.state.agent_queue = recorder
    app.state.llm_provider = agent_env.llm
    app.state.agent_sse_poll_seconds = 0.05
    return recorder


def runs_path(world: World) -> str:
    return f"/workspaces/{world.ws_a}/agent/runs"


async def create(api: Api, actor: Actor, world: World, **body: Any) -> Any:
    return await api.post(actor, runs_path(world), {"request": "Summarize the roadmap", **body})


async def test_create_run_returns_202_queued_and_enqueues(
    api: Api, world: World, queue: RecordingQueue
) -> None:
    r = await create(api, world.a, world)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"
    assert body["source"] == "web"
    assert body["request"] == "Summarize the roadmap"
    assert body["usage"]["llm_calls"] == 0
    assert body["limits"]["max_steps"] == 8
    assert body["plan"] == []
    assert queue.enqueued == [UUID(body["id"])]
    assert "user_id" not in body and "thread_id" not in body  # internals are not exposed


async def test_same_idempotency_key_returns_the_existing_run(
    api: Api, world: World, queue: RecordingQueue
) -> None:
    key = "idem-key-0001"
    first = await create(api, world.a, world, idempotency_key=key)
    again = await create(api, world.a, world, idempotency_key=key)
    assert first.status_code == 202
    assert again.status_code == 200
    assert again.json()["id"] == first.json()["id"]
    assert queue.enqueued == [UUID(first.json()["id"])]  # not enqueued twice
    # the key is scoped to the user: another user's run with the same key is a new run
    other = await api.post(
        world.editor, runs_path(world), {"request": "Hello there", "idempotency_key": key}
    )
    assert other.status_code == 202
    assert other.json()["id"] != first.json()["id"]


async def test_concurrent_submits_with_one_key_create_one_run(
    api: Api, world: World, queue: RecordingQueue
) -> None:
    key = "idem-key-race1"
    results = await asyncio.gather(
        *(create(api, world.a, world, idempotency_key=key) for _ in range(4))
    )
    assert {r.status_code for r in results} <= {200, 202}
    assert len({r.json()["id"] for r in results}) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"request": ""},
        {"request": "x" * 4001},
        {"request": "ok", "idempotency_key": "short"},
        {"request": "ok", "idempotency_key": "has spaces in it"},
        {"request": "ok", "workspace_id": str(uuid4())},
    ],
)
async def test_invalid_bodies_are_rejected(
    api: Api, world: World, queue: RecordingQueue, body: dict[str, Any]
) -> None:
    r = await api.post(world.a, runs_path(world), body)
    assert r.status_code == 422
    assert queue.enqueued == []


async def test_non_member_cannot_create_or_list(
    api: Api, world: World, queue: RecordingQueue
) -> None:
    assert (await create(api, world.b, world)).status_code == 404
    assert (await api.get(world.b, runs_path(world))).status_code == 404


async def test_other_users_run_is_404_everywhere(
    api: Api, world: World, queue: RecordingQueue
) -> None:
    run_id = (await create(api, world.a, world)).json()["id"]
    path = f"{runs_path(world)}/{run_id}"
    for actor in (world.b, world.editor):  # a stranger and a member who is not the owner
        assert (await api.get(actor, path)).status_code == 404
        assert (await api.get(actor, path + "/events")).status_code == 404
        assert (await api.post(actor, path + "/cancel")).status_code == 404
        assert (await api.post(actor, path + "/retry")).status_code == 404
    listed = await api.get(world.editor, runs_path(world))
    assert listed.status_code == 200
    assert listed.json()["items"] == []
    mine = await api.get(world.a, runs_path(world))
    assert [i["id"] for i in mine.json()["items"]] == [run_id]


async def test_list_is_newest_first_with_cursor(
    api: Api, world: World, queue: RecordingQueue
) -> None:
    ids = [
        (await create(api, world.a, world, request=f"Run number {i}")).json()["id"]
        for i in range(3)
    ]
    page1 = (await api.get(world.a, runs_path(world), limit=2)).json()
    assert [i["id"] for i in page1["items"]] == [ids[2], ids[1]]
    page2 = (await api.get(world.a, runs_path(world), limit=2, cursor=page1["next_cursor"])).json()
    assert [i["id"] for i in page2["items"]] == [ids[0]]
    assert page2["next_cursor"] is None


async def test_agent_not_configured_returns_503_and_creates_nothing(
    api: Api, world: World, queue: RecordingQueue, app: FastAPI
) -> None:
    app.state.llm_provider = None
    r = await create(api, world.a, world)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "agent_not_configured"
    assert (await api.get(world.a, runs_path(world))).json()["items"] == []
    assert queue.enqueued == []


async def test_agent_disabled_returns_503(
    api: Api, world: World, queue: RecordingQueue, app: FastAPI
) -> None:
    app.state.settings.agent_enabled = False
    r = await create(api, world.a, world)
    assert (r.status_code, r.json()["error"]["code"]) == (503, "agent_not_configured")


async def test_rate_limit_and_active_run_cap(
    api: Api, world: World, queue: RecordingQueue, app: FastAPI
) -> None:
    redis: Redis = app.state.redis
    app.state.agent_rate_limiter = AgentRateLimiter(redis)
    app.state.settings.agent_rate_limit_per_minute = 2
    assert (await create(api, world.a, world)).status_code == 202
    assert (await create(api, world.a, world)).status_code == 202
    limited = await create(api, world.a, world)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert "Retry-After" in limited.headers
    # other users are not affected
    assert (
        await api.post(world.editor, runs_path(world), {"request": "My own run"})
    ).status_code == 202


async def test_too_many_active_runs(
    api: Api, world: World, queue: RecordingQueue, app: FastAPI
) -> None:
    app.state.settings.agent_max_active_runs_per_user = 2
    assert (await create(api, world.a, world)).status_code == 202
    assert (await create(api, world.a, world)).status_code == 202
    r = await create(api, world.a, world)
    assert (r.status_code, r.json()["error"]["code"]) == (429, "too_many_active_runs")


async def test_redis_down_keeps_run_queued(api: Api, world: World, app: FastAPI) -> None:
    app.state.llm_provider = ScriptedLLM()
    dead: Redis = Redis.from_url("redis://127.0.0.1:1", socket_connect_timeout=0.2)
    app.state.agent_queue = AgentQueue.from_redis(dead, "devasya:test:dead")
    r = await create(api, world.a, world)
    await dead.aclose()
    assert r.status_code == 202
    assert r.json()["status"] == "queued"
    again = await api.get(world.a, f"{runs_path(world)}/{r.json()['id']}")
    assert again.json()["run"]["status"] == "queued"


async def test_real_queue_enqueues_job_with_attempt_id(
    api: Api, world: World, app: FastAPI, agent_env: AgentEnv
) -> None:
    app.state.llm_provider = agent_env.llm
    app.state.agent_queue = AgentQueue.from_redis(
        app.state.redis, agent_env.settings.agent_queue_name
    )
    run_id = (await create(api, world.a, world)).json()["id"]
    redis: Redis = app.state.redis
    queued = await redis.zrange(agent_env.settings.agent_queue_name, 0, -1)
    assert [q.decode() for q in queued] == [f"agent:{run_id}:0"]
    await redis.delete(agent_env.settings.agent_queue_name, f"arq:job:agent:{run_id}:0")


async def test_detail_events_tool_calls_and_changesets_after_a_run(
    api: Api, world: World, queue: RecordingQueue, agent_env: AgentEnv
) -> None:
    env = agent_env
    env.llm.plan = SEARCH_THEN_PROPOSE
    env.llm.args = script_for(world)
    run_id = (await create(api, world.editor, world)).json()["id"]
    assert await env.execute(UUID(run_id)) == "waiting_approval"

    detail = (await api.get(world.editor, f"{runs_path(world)}/{run_id}")).json()
    assert detail["run"]["status"] == "waiting_approval"
    assert [s["status"] for s in detail["run"]["plan"]] == ["done", "done"]
    assert [e["type"] for e in detail["events"]][-2:] == ["approval.waiting", "status"]
    assert [c["tool_name"] for c in detail["tool_calls"]] == ["search_workspace", "propose_edit"]
    assert "arguments" not in json.dumps(detail["tool_calls"])  # never returned verbatim
    assert len(detail["changesets"]) == 1
    assert detail["changesets"][0]["status"] == "awaiting_approval"
    assert detail["changesets"][0]["page_title"] == "A root"
    assert detail["changesets"][0]["agent_run_id"] == run_id


async def test_events_json_after_seq(
    api: Api, world: World, queue: RecordingQueue, agent_env: AgentEnv
) -> None:
    env = agent_env
    env.llm.plan = [{"title": "Search", "tool": "search_workspace"}]
    env.llm.args = script_for(world)
    run_id = (await create(api, world.a, world)).json()["id"]
    await env.execute(UUID(run_id))
    path = f"{runs_path(world)}/{run_id}/events"
    everything = (await api.get(world.a, path)).json()
    seqs = [e["seq"] for e in everything]
    assert seqs == sorted(seqs) and seqs[0] == 1
    later = (await api.get(world.a, path, after_seq=seqs[3])).json()
    assert [e["seq"] for e in later] == seqs[4:]


async def test_sse_streams_real_events_until_terminal_status(
    api: Api, world: World, queue: RecordingQueue, agent_env: AgentEnv
) -> None:
    env = agent_env
    env.llm.plan = [{"title": "Search", "tool": "search_workspace"}]
    env.llm.args = script_for(world)
    run_id = (await create(api, world.a, world)).json()["id"]
    path = f"/api/v1{runs_path(world)}/{run_id}/events"
    headers = {**world.a.headers, "Accept": "text/event-stream"}

    async def stream() -> str:
        r = await api.client.get(path, headers=headers)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        return r.text

    reader = asyncio.create_task(stream())
    await asyncio.sleep(0.3)  # the stream is open while the run is still queued
    assert not reader.done()
    assert await env.execute(UUID(run_id)) == "completed"
    body = await asyncio.wait_for(reader, 20)

    frames = [f for f in body.split("\n\n") if f and not f.startswith(":")]
    ids = [int(f.split("\n")[0].removeprefix("id: ")) for f in frames]
    assert ids == sorted(ids) and len(ids) == len(set(ids))
    types = [f.split("\n")[1].removeprefix("event: ") for f in frames]
    assert types[0] == "status" and types[-1] == "status"
    assert "tool.completed" in types and "summary" in types
    last = json.loads(frames[-1].split("data: ")[1])
    assert last["payload"] == {"status": "completed"}
    # resume after a given id (Last-Event-ID) returns only later events
    resumed = await api.client.get(path, headers={**headers, "Last-Event-ID": str(ids[2])})
    assert [
        int(f.split("\n")[0].removeprefix("id: "))
        for f in resumed.text.split("\n\n")
        if f.startswith("id:")
    ] == ids[3:]


async def test_sse_for_another_users_run_is_404(
    api: Api, world: World, queue: RecordingQueue
) -> None:
    run_id = (await create(api, world.a, world)).json()["id"]
    r = await api.client.get(
        f"/api/v1{runs_path(world)}/{run_id}/events",
        headers={**world.b.headers, "Accept": "text/event-stream"},
    )
    assert r.status_code == 404


async def test_cancel_terminal_run_is_409(
    api: Api, world: World, queue: RecordingQueue, agent_env: AgentEnv
) -> None:
    env = agent_env
    env.llm.plan = [{"title": "Think", "tool": None}]
    run_id = (await create(api, world.a, world)).json()["id"]
    await env.execute(UUID(run_id))
    r = await api.post(world.a, f"{runs_path(world)}/{run_id}/cancel")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "run_finished")


async def test_cancel_queued_run_then_worker_marks_it_cancelled(
    api: Api, world: World, queue: RecordingQueue, agent_env: AgentEnv
) -> None:
    run_id = (await create(api, world.a, world)).json()["id"]
    r = await api.post(world.a, f"{runs_path(world)}/{run_id}/cancel")
    assert r.status_code == 202
    assert UUID(run_id) in queue.resumes  # a job exists to observe the flag
    assert await agent_env.execute(UUID(run_id)) == "cancelled"
    detail = (await api.get(world.a, f"{runs_path(world)}/{run_id}")).json()
    assert detail["run"]["status"] == "cancelled"


async def test_cancel_run_waiting_for_approval(
    api: Api, world: World, queue: RecordingQueue, agent_env: AgentEnv
) -> None:
    env = agent_env
    env.llm.plan = SEARCH_THEN_PROPOSE
    env.llm.args = script_for(world)
    run_id = (await create(api, world.editor, world)).json()["id"]
    assert await env.execute(UUID(run_id)) == "waiting_approval"
    assert (await api.post(world.editor, f"{runs_path(world)}/{run_id}/cancel")).status_code == 202
    assert await env.execute(UUID(run_id)) == "cancelled"
    detail = (await api.get(world.editor, f"{runs_path(world)}/{run_id}")).json()
    # the proposal stays pending for the user to reject; nothing was applied or undone
    assert detail["changesets"][0]["status"] == "awaiting_approval"


async def test_retry_only_for_failed_runs(
    api: Api, world: World, queue: RecordingQueue, agent_env: AgentEnv
) -> None:
    env = agent_env
    run_id = (await create(api, world.a, world)).json()["id"]
    path = f"{runs_path(world)}/{run_id}/retry"
    r = await api.post(world.a, path)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "run_not_failed")

    from devasya_api.llm.errors import LLMUnavailableError

    env.llm.errors["plan"] = [LLMUnavailableError()] * 3
    assert await env.execute(UUID(run_id)) == "failed"
    env.llm.plan = [{"title": "Think", "tool": None}]
    r = await api.post(world.a, path)
    assert r.status_code == 202
    assert UUID(run_id) in queue.resumes
    assert await env.execute(UUID(run_id)) == "completed"
