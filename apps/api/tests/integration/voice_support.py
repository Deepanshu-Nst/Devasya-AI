"""Harness for voice integration tests: real uvicorn + ``websockets`` client against the real app.

The app (real Postgres/RLS, Redis, retrieval, Ask pipeline with the deterministic fake LLM)
is served on an ephemeral port; ``lifespan`` is driven by the ``app`` fixture, not uvicorn.
Providers are REAL local ones unless a test installs the labelled FAKE ones.
"""

# ruff: noqa: ASYNC109

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import pytest
import uvicorn
from fastapi import FastAPI
from sqlalchemy import text
from websockets.asyncio.client import ClientConnection, connect

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from devasya_api.voice.framing import unpack_audio_frame
from devasya_api.voice.providers.factory import VoiceProviders, build_providers
from tests.integration.ask_support import AskEnv, ask_env  # noqa: F401
from tests.integration.conftest import Actor
from tests.integration.knowledge_support import kenv  # noqa: F401
from tests.unit.jwt_support import JwksServer, SigningKey
from tests.unit.voice_support import HAS_SPEECH_EXTRA, frames, silence_pcm, speech_pcm

ORIGIN = "http://localhost:3000"
MODEL_FILE = "kokoro-v1.0.int8.onnx"


class VoiceClient:
    """Collects every server message in arrival order (JSON and binary interleaved)."""

    def __init__(self, ws: ClientConnection) -> None:
        self.ws = ws
        self.events: list[tuple[str, Any]] = []  # ("json", dict) | ("audio", (turn, seq, pcm))
        self.close_code: int | None = None
        self._cond = asyncio.Condition()
        self._pump_task = asyncio.create_task(self._pump())

    async def _pump(self) -> None:
        try:
            async for raw in self.ws:
                async with self._cond:
                    if isinstance(raw, bytes):
                        self.events.append(("audio", unpack_audio_frame(raw)))
                    else:
                        self.events.append(("json", json.loads(raw)))
                    self._cond.notify_all()
        except Exception:  # noqa: BLE001, S110 - connection closed
            pass
        finally:
            self.close_code = self.ws.close_code
            async with self._cond:
                self._cond.notify_all()

    @property
    def messages(self) -> list[dict[str, Any]]:
        return [p for k, p in self.events if k == "json"]

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.messages if m["type"] == kind]

    def audio(self, turn_id: int | None = None) -> list[tuple[int, int, bytes]]:
        return [p for k, p in self.events if k == "audio" and (turn_id is None or p[0] == turn_id)]

    async def send(self, message: dict[str, Any]) -> None:
        await self.ws.send(json.dumps(message))

    async def until(self, predicate: Callable[[], bool], timeout: float = 30.0) -> None:
        async with self._cond:
            try:
                await asyncio.wait_for(self._cond.wait_for(predicate), timeout)
            except TimeoutError:
                kinds = [p["type"] if k == "json" else "audio" for k, p in self.events]
                raise AssertionError(f"timeout; events so far: {_compress(kinds)}") from None

    async def utter(self, *, realtime: bool = True, trailing_ms: int = 1000) -> None:
        """Send the real-speech fixture followed by silence, paced like a microphone."""
        for frame in frames(speech_pcm() + silence_pcm(trailing_ms)):
            await self.ws.send(frame)
            if realtime:
                await asyncio.sleep(0.02)

    async def close(self) -> None:
        await self.ws.close()
        await self._pump_task


def _compress(kinds: list[str]) -> list[str]:
    out: list[str] = []
    for k in kinds:
        if out and out[-1].startswith(k):
            out[-1] = f"{k} x{int(out[-1].split(' x')[1]) + 1}" if " x" in out[-1] else f"{k} x2"
        else:
            out.append(k)
    return out


@dataclass
class VoiceEnv:
    ask: AskEnv
    port: int
    server: uvicorn.Server
    task: asyncio.Task[None]
    clients: list[VoiceClient] = field(default_factory=list)

    @property
    def app(self) -> Any:
        return self.ask.app

    def set_providers(self, providers: VoiceProviders) -> None:
        self.app.state.voice_providers = providers

    async def create_session(self, actor: Actor, workspace_id: UUID, **body: Any) -> dict[str, Any]:
        body.setdefault("mode", "ask")
        r = await self.ask.api.post(actor, f"/workspaces/{workspace_id}/voice/sessions", body)
        assert r.status_code == 201, r.text
        data: dict[str, Any] = r.json()
        return data

    async def connect(
        self, session: dict[str, Any], *, origin: str | None = ORIGIN, auth: bool = True
    ) -> VoiceClient:
        ws = await connect(
            f"ws://127.0.0.1:{self.port}/api/v1/voice/ws",
            origin=origin,  # type: ignore[arg-type]
            max_size=None,
            open_timeout=10,
        )
        client = VoiceClient(ws)
        self.clients.append(client)
        if auth:
            await client.send({"type": "auth", "ticket": session["ticket"]})
        return client

    async def open(
        self, actor: Actor | None = None, workspace_id: UUID | None = None, **body: Any
    ) -> tuple[VoiceClient, dict[str, Any]]:
        actor = actor or self.ask.owner
        session = await self.create_session(actor, workspace_id or self.ask.ws, **body)
        client = await self.connect(session)
        await client.until(lambda: bool(client.of("ready")))
        return client, session

    async def row(self, user_id: UUID, session_id: str) -> dict[str, Any] | None:
        factory = self.app.state.session_factory
        from devasya_api.ask.pipeline import tenant_transaction

        async with tenant_transaction(factory, user_id) as s:
            result = await s.execute(
                text(
                    "SELECT status, end_reason, turns, metrics, mode, asr_provider, tts_provider, "
                    "conversation_id, ended_at FROM voice_sessions WHERE id = :i"
                ),
                {"i": session_id},
            )
            found = result.mappings().first()
            return dict(found) if found else None

    async def wait_row_ended(
        self, user_id: UUID, session_id: str, timeout: float = 10
    ) -> dict[str, Any]:
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            row = await self.row(user_id, session_id)
            if row and row["status"] != "active":
                return row
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError(f"session row did not end: {row}")
            await asyncio.sleep(0.05)

    async def messages(self, user_id: UUID, conversation_id: str) -> list[dict[str, Any]]:
        from devasya_api.ask.pipeline import tenant_transaction

        async with tenant_transaction(self.app.state.session_factory, user_id) as s:
            result = await s.execute(
                text(
                    "SELECT role, status, content, metadata FROM messages "
                    "WHERE conversation_id = :c ORDER BY created_at, role DESC"
                ),
                {"c": conversation_id},
            )
            return [dict(r) for r in result.mappings()]

    async def slot_count(self) -> int:
        redis = self.app.state.redis
        return int(await redis.zcard("devasya:voice:sessions"))


def local_models_available(settings: Settings) -> bool:
    return HAS_SPEECH_EXTRA and (settings.voice_tts_model_dir / MODEL_FILE).is_file()


@pytest.fixture
async def app(settings: Settings, signing_key: SigningKey) -> AsyncIterator[FastAPI]:
    """Same as the shared ``app`` fixture, without the MCP mount's task-group lifespan.

    The MCP session manager enters an anyio task group during lifespan; pytest-asyncio runs
    fixture setup and teardown in different tasks, which anyio rejects at teardown. Voice does
    not use MCP, so it is switched off for these tests.
    """
    application = create_app(settings)
    application.state.mcp_runtime = None
    application.state.auth_verifier = build_auth_verifier(
        settings, fetcher=JwksServer([signing_key])
    )
    async with application.router.lifespan_context(application):
        yield application


async def start_server(app: FastAPI) -> tuple[uvicorn.Server, asyncio.Task[None], int]:
    """Serve ``app`` on an ephemeral port (lifespan is owned by the fixture, not uvicorn)."""
    config = uvicorn.Config(
        app, host="127.0.0.1", port=0, lifespan="off", log_level="warning", ws="websockets-sansio"
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        if task.done():
            task.result()
        await asyncio.sleep(0.02)
    return server, task, int(server.servers[0].sockets[0].getsockname()[1])


@pytest.fixture
async def voice_env(ask_env: AskEnv) -> AsyncIterator[VoiceEnv]:  # noqa: F811
    app = ask_env.app
    base: Settings = app.state.settings
    settings = base.model_copy(
        update={
            "voice_enabled": True,
            "voice_asr_provider": "local",
            "voice_tts_provider": "local",
            "voice_partial_interval_ms": 300,
            "voice_endpoint_silence_ms": 600,
            "voice_rate_limit_per_minute": 1000,
            "voice_max_sessions_per_user": 50,
            "voice_max_sessions": 500,
            "cors_allowed_origins": [ORIGIN],
        }
    )
    app.state.settings = settings
    app.state.voice_providers = build_providers(settings)
    redis = app.state.redis
    server, task, port = await start_server(app)
    env = VoiceEnv(ask_env, port, server, task)
    yield env
    for client in env.clients:
        if not client.ws.close_code:
            await client.ws.close()
    server.should_exit = True
    await task
    await redis.delete("devasya:voice:sessions")
