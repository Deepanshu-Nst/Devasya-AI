"""Voice DELEGATE end to end: real agent graph, real changeset service, real RLS.

DETERMINISTIC FAKES: the LLM is ``ScriptedLLM`` (agent tests), the document service is the
in-memory ``FakeDocuments`` (changeset tests) and ASR/TTS/VAD are the labelled voice fakes
(the spoken words are scripted). Everything between them is real: ``ServiceAgentPort`` /
``ServiceChangesetPort``, ``agents.service.create_run``, the LangGraph runtime with
checkpoints (executed in-process by a fake queue instead of the ARQ worker), the tool
registry, ``ChangesetService`` approve/reject and Postgres row level security.
"""

# ruff: noqa: F811, PT018

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from devasya_api.agents.checkpoint import open_checkpointer
from devasya_api.agents.runtime import AgentRuntime
from devasya_api.agents.store import RunStore
from devasya_api.core.config import Settings
from devasya_api.services.changesets import ChangesetService
from devasya_api.tools.registry import ToolContext, ToolRegistry
from devasya_api.tools.services import build_tool_services
from devasya_api.tools.workspace import build_workspace_tools
from devasya_api.voice.providers.factory import VoiceProviders
from devasya_api.voice.providers.fake import FakeASR, FakeTTS, FakeVAD
from tests.integration.agent_support import ScriptedLLM, make_settings
from tests.integration.changeset_support import FakeDocuments
from tests.integration.conftest import Actor, Api, World
from tests.integration.voice_support import (
    ORIGIN,
    VoiceClient,
    VoiceEnv,
    app,  # noqa: F401
    start_server,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def settings() -> Settings:
    return make_settings(
        voice_asr_provider="fake",
        voice_tts_provider="fake",
        voice_rate_limit_per_minute=600,
        voice_endpoint_silence_ms=600,
        voice_max_sessions_per_user=10,
        cors_allowed_origins=[ORIGIN],
    )


class InProcessQueue:
    """Stands in for the ARQ queue: executes the run in this process (the real graph)."""

    def __init__(self, runtime: AgentRuntime) -> None:
        self.runtime = runtime
        self.tasks: list[asyncio.Task[str]] = []

    async def enqueue(self, run_id: UUID, attempts: int = 0) -> bool:
        self.tasks.append(asyncio.create_task(self.runtime.execute(run_id)))
        return True

    async def on_run_decided(self, run_id: UUID) -> None:
        await self.enqueue(run_id)


@dataclass
class DelegateEnv:
    voice: VoiceEnv
    world: World
    docs: FakeDocuments
    llm: ScriptedLLM
    service: ChangesetService
    registry: ToolRegistry
    settings: Settings
    asr: FakeASR
    api: Api
    created: list[UUID] = field(default_factory=list)

    @property
    def page(self) -> str:
        return str(self.world.root_a["id"])

    def script(self, notes: list[str]) -> None:
        self.llm.plan = [{"title": f"Add {n}", "tool": "append_to_page"} for n in notes]
        self.llm.args = {
            "append_to_page": [{"page_id": self.page, "content_markdown": n} for n in notes]
        }

    async def distractor(self, actor: Actor) -> UUID:
        """Another pending changeset of the same user, outside the voice run."""
        ctx = ToolContext(
            user_id=actor.user_id,
            workspace_id=self.world.ws_a,
            origin="agent",
            session_factory=self.voice.app.state.session_factory,
            settings=self.settings,
            services=build_tool_services(self.settings, documents=self.docs),
        )
        result = await self.registry.invoke(
            ctx,
            "append_to_page",
            {"page_id": self.page, "content_markdown": "Unrelated pending note"},
        )
        assert result.ok and result.output
        return UUID(result.output["changeset_id"])

    async def status(self, changeset_id: UUID | str) -> str:
        r = await self.api.get(
            self.world.a, f"/workspaces/{self.world.ws_a}/changesets/{changeset_id}"
        )
        assert r.status_code == 200, r.text
        return str(r.json()["status"])

    async def open(
        self, actor: Actor | None = None, say: list[str] | None = None
    ) -> tuple[VoiceClient, dict[str, Any]]:
        if say is not None:
            self.asr.script[:] = say
        return await self.voice.open(actor or self.world.a, self.world.ws_a, mode="delegate")

    async def run_status(self, run_id: str) -> str:
        async with self.voice.app.state.session_factory() as s, s.begin():
            await s.execute(
                text("SELECT set_config('app.user_id', :u, true)"),
                {"u": str(self.world.a.user_id)},
            )
            return str(
                (
                    await s.execute(
                        text("SELECT status FROM agent_runs WHERE id = :i"), {"i": run_id}
                    )
                ).scalar_one()
            )


def finals_reached(client: VoiceClient, n: int) -> Callable[[], bool]:
    return lambda: len(client.of("transcript.final")) >= n


def turns_settled(client: VoiceClient, started: int) -> Callable[[], bool]:
    return lambda: (
        len(client.of("turn.started")) >= started
        and len(client.of("turn.started")) == len(client.of("turn.done"))
    )


async def quiet(client: VoiceClient, turns: int) -> None:
    """Wait until ``turns`` turns have finished (the spoken notices are over)."""
    await client.until(lambda: len(client.of("turn.done")) >= turns, timeout=40)


@pytest.fixture
async def dg(
    app: FastAPI,
    api: Api,
    world: World,
    settings: Settings,
    app_engine: AsyncEngine,
    worker_engine: AsyncEngine,
) -> AsyncIterator[DelegateEnv]:
    pool, saver = await open_checkpointer(settings, max_size=4)
    app_sessions = async_sessionmaker(app_engine, expire_on_commit=False)
    worker_sessions = async_sessionmaker(worker_engine, expire_on_commit=False)
    docs = FakeDocuments()
    docs.seed(UUID(world.root_a["id"]), [("b1", "Alpha"), ("b2", "Beta")])
    registry = ToolRegistry()
    for spec in build_workspace_tools():
        registry.register(spec)
    registry.freeze()
    llm = ScriptedLLM()
    runtime = AgentRuntime(
        settings=settings,
        store=RunStore(
            worker_sessions,
            lease_seconds=settings.agent_lease_seconds,
            approval_ttl_hours=settings.agent_approval_ttl_hours,
        ),
        app_sessions=app_sessions,
        registry=registry,
        tool_services=build_tool_services(settings, documents=docs),
        llm_provider=llm,
        checkpointer=saver,
        poll_seconds=0.05,
    )
    queue = InProcessQueue(runtime)
    service = ChangesetService(
        session_factory=app.state.session_factory,
        settings=settings,
        documents=docs,
        on_run_decided=queue.on_run_decided,
    )
    app.state.llm_provider = llm
    app.state.agent_queue = queue
    app.state.changeset_service = service
    app.state.voice_agent_port.poll_seconds = 0.1
    asr = FakeASR(["add a note"])
    app.state.voice_providers = VoiceProviders(asr, FakeTTS(), FakeVAD())
    server, task, port = await start_server(app)
    ask_like = SimpleNamespace(app=app, api=api, owner=world.a, ws=world.ws_a)
    voice = VoiceEnv(ask_like, port, server, task)  # type: ignore[arg-type]
    env = DelegateEnv(voice, world, docs, llm, service, registry, settings, asr, api)
    try:
        yield env
    finally:
        for client in voice.clients:
            if not client.ws.close_code:
                await client.ws.close()
        server.should_exit = True
        await task
        for t in queue.tasks:
            if not t.done():
                t.cancel()
        await asyncio.gather(*queue.tasks, return_exceptions=True)
        async with worker_sessions() as cleanup, cleanup.begin():
            await cleanup.execute(
                text(
                    "UPDATE agent_runs SET status = 'cancelled', completed_at = now(), "
                    "lease_owner = NULL, lease_expires_at = NULL WHERE workspace_id = ANY(:w) "
                    "AND status IN ('queued', 'planning', 'running', 'waiting_approval')"
                ).bindparams(bindparam("w", type_=ARRAY(PG_UUID(as_uuid=True)))),
                {"w": [world.ws_a, world.ws_b]},
            )
        async with pool.connection() as conn:
            for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                for run in [m for c in voice.clients for m in c.of("agent.run")]:
                    await conn.execute(
                        f"DELETE FROM {table} WHERE thread_id = %s",  # noqa: S608
                        (run["run_id"],),
                    )
        await pool.close()
        await app.state.redis.delete("devasya:voice:sessions")


async def test_spoken_yes_approves_only_the_presented_changeset(dg: DelegateEnv) -> None:
    dg.script(["First voice note", "Second voice note"])
    other = await dg.distractor(dg.world.a)
    client, session = await dg.open(say=["add two notes to the roadmap", "yes", "no"])
    await client.utter(realtime=False)

    await client.until(lambda: bool(client.of("changeset.pending")), timeout=40)
    run = client.of("agent.run")[0]
    first = client.of("changeset.pending")[0]
    assert first["spoken_summary"] and first["summary"] and first["confirmation_id"]
    kinds = {m["event_type"] for m in client.of("agent.event")}
    assert {"plan", "changeset.proposed", "approval.waiting"} <= kinds
    # presenting a changeset never decides it
    assert await dg.status(first["changeset_id"]) == "awaiting_approval"
    assert dg.docs.apply_calls == 0
    await quiet(client, 2)

    await client.utter(realtime=False)  # "yes"
    await client.until(lambda: bool(client.of("changeset.decided")), timeout=40)
    decided = client.of("changeset.decided")[0]
    assert decided == {
        "type": "changeset.decided",
        "changeset_id": first["changeset_id"],
        "status": "applied",
    }
    assert await dg.status(first["changeset_id"]) == "applied"
    assert "First voice note" in dg.docs.texts(UUID(dg.page)) or any(
        "First voice note" in t for t in dg.docs.texts(UUID(dg.page))
    )
    assert dg.docs.apply_calls == 1
    # the run's second changeset is presented next, with its own confirmation id, and is untouched
    await client.until(lambda: len(client.of("changeset.pending")) == 2, timeout=40)
    second = client.of("changeset.pending")[1]
    assert second["changeset_id"] != first["changeset_id"]
    assert second["confirmation_id"] != first["confirmation_id"]
    assert await dg.status(second["changeset_id"]) == "awaiting_approval"
    # another pending changeset of the same user, outside the run, is untouched too
    assert await dg.status(other) == "awaiting_approval"
    assert await dg.run_status(run["run_id"]) == "waiting_approval"
    await quiet(client, 4)

    await client.utter(realtime=False)  # "no"
    await client.until(lambda: len(client.of("changeset.decided")) == 2, timeout=40)
    assert client.of("changeset.decided")[1]["status"] == "rejected"
    assert await dg.status(second["changeset_id"]) == "rejected"
    assert await dg.status(other) == "awaiting_approval"
    assert dg.docs.apply_calls == 1
    # the run resumes after the last decision and ends with a spoken summary
    await client.until(
        lambda: any(m["event_type"] == "summary" for m in client.of("agent.event")), timeout=60
    )
    for _ in range(50):  # the terminal status flips right after the last event
        if await dg.run_status(run["run_id"]) == "completed":
            break
        await asyncio.sleep(0.1)
    assert await dg.run_status(run["run_id"]) == "completed"
    row = await dg.voice.row(dg.world.a.user_id, session["session_id"])
    assert row is not None and row["mode"] == "delegate"
    # created with source voice and the session's conversation (none yet)
    async with dg.voice.app.state.session_factory() as s, s.begin():
        await s.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(dg.world.a.user_id)}
        )
        source = (
            await s.execute(
                text("SELECT source FROM agent_runs WHERE id = :i"), {"i": run["run_id"]}
            )
        ).scalar_one()
    assert source == "voice"


async def test_confirmation_id_is_bound_single_use_and_session_scoped(dg: DelegateEnv) -> None:
    dg.script(["Only note"])
    other = await dg.distractor(dg.world.a)
    client, _ = await dg.open(say=["add a note to the roadmap"])
    await client.send({"type": "config", "hands_free": True})
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("changeset.pending")), timeout=40)
    pending = client.of("changeset.pending")[0]
    cid, conf = pending["changeset_id"], pending["confirmation_id"]

    async def errors_after(c: VoiceClient, message: dict[str, Any]) -> list[str]:
        before = len(c.of("error"))
        await c.send(message)
        await c.until(lambda: len(c.of("error")) > before)
        return [e["code"] for e in c.of("error")[before:]]

    # wrong confirmation, or the right one for a different changeset: refused
    assert await errors_after(
        client, {"type": "approve", "changeset_id": cid, "confirmation_id": "x"}
    ) == ["confirmation_mismatch"]
    assert await errors_after(
        client, {"type": "approve", "changeset_id": str(other), "confirmation_id": conf}
    ) == ["confirmation_mismatch"]
    # another session of the same user and a session of another user cannot use it
    same_user, _ = await dg.open(dg.world.a)
    editor, _ = await dg.open(dg.world.editor)
    for c in (same_user, editor):
        assert await errors_after(
            c, {"type": "approve", "changeset_id": cid, "confirmation_id": conf}
        ) == ["confirmation_mismatch"]
        assert await errors_after(
            c, {"type": "reject", "changeset_id": cid, "confirmation_id": conf}
        ) == ["confirmation_mismatch"]
    assert await dg.status(cid) == "awaiting_approval"
    assert await dg.status(other) == "awaiting_approval"
    assert dg.docs.apply_calls == 0

    ok = {"type": "approve", "changeset_id": cid, "confirmation_id": conf}
    await client.send(ok)
    await client.until(lambda: bool(client.of("changeset.decided")), timeout=40)
    assert await dg.status(cid) == "applied"
    assert await errors_after(client, ok) == ["confirmation_mismatch"]  # single use
    assert dg.docs.apply_calls == 1
    assert await dg.status(other) == "awaiting_approval"


async def test_ambiguous_answer_reasks_and_never_approves(dg: DelegateEnv) -> None:
    dg.script(["Careful note"])
    client, _ = await dg.open(
        say=["add a note", "yes but make it longer first", "what does it change", "approve"]
    )
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("changeset.pending")), timeout=40)
    cid = client.of("changeset.pending")[0]["changeset_id"]
    await quiet(client, 2)

    for n in (2, 3):
        await client.utter(realtime=False)
        await client.until(finals_reached(client, n), timeout=40)
        # the re-ask is spoken as a notice turn; wait until it has finished
        await client.until(turns_settled(client, n + 1), timeout=40)
        assert await dg.status(cid) == "awaiting_approval"
        assert not client.of("changeset.decided")
        assert dg.docs.apply_calls == 0
    assert len(client.of("changeset.pending")) == 1  # still the same pending changeset

    await client.utter(realtime=False)  # a clear "approve"
    await client.until(lambda: bool(client.of("changeset.decided")), timeout=40)
    assert client.of("changeset.decided")[0]["status"] == "applied"
    assert await dg.status(cid) == "applied"


async def test_barge_in_does_not_cancel_the_run_but_cancel_does(dg: DelegateEnv) -> None:
    dg.script(["Slow note"])
    client, _ = await dg.open(say=["add a note"])
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("changeset.pending")), timeout=40)
    run_id = client.of("agent.run")[0]["run_id"]
    await client.send({"type": "interrupt"})
    await asyncio.sleep(0.3)
    assert await dg.run_status(run_id) == "waiting_approval"
    await client.send({"type": "cancel"})
    for _ in range(100):
        if await dg.run_status(run_id) == "cancelled":
            break
        await asyncio.sleep(0.2)
    assert await dg.run_status(run_id) == "cancelled"
    # the proposed changeset stays pending for the user to decide
    assert await dg.status(client.of("changeset.pending")[0]["changeset_id"]) == "awaiting_approval"


async def test_viewer_voice_task_is_read_only(dg: DelegateEnv) -> None:
    """G3: a viewer's spoken task runs, but it can never propose or apply a change."""
    dg.script(["Viewer note"])
    viewer = dg.world.viewer
    client, _session = await dg.open(viewer, say=["add a note to the roadmap", "yes"])
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("agent.run")), timeout=40)
    run_id = client.of("agent.run")[0]["run_id"]
    status = ""
    for _ in range(300):
        async with dg.voice.app.state.session_factory() as s, s.begin():
            await s.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": str(viewer.user_id)}
            )
            status = str(
                (
                    await s.execute(
                        text("SELECT status FROM agent_runs WHERE id = :i"), {"i": run_id}
                    )
                ).scalar_one()
            )
        if status in ("completed", "failed", "cancelled"):
            break
        await asyncio.sleep(0.1)
    assert status in ("completed", "failed")
    assert not client.of("changeset.pending")
    assert dg.docs.apply_calls == 0
    # The write tool was never offered to the viewer's task; asking for it anyway is refused.
    first_prompt = "\n".join(m.content for m in dg.llm.calls[0][1])
    assert "append_to_page" not in first_prompt
    assert "unknown tool 'append_to_page'" in dg.llm.prompt_text
    r = await dg.api.get(viewer, f"/workspaces/{dg.world.ws_a}/changesets")
    assert r.status_code == 200
    assert r.json()["items"] == []
