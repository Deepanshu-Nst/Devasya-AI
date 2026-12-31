"""WebSocket transport for voice: origin check, first-message ticket auth, read loop."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketState

from devasya_api.core.config import Settings
from devasya_api.voice import service
from devasya_api.voice.access import (
    VoiceAccessWatcher,
    VoiceSessionRegistry,
    asyncpg_dsn,
    membership_check,
)
from devasya_api.voice.limits import SessionSlots
from devasya_api.voice.session import VoiceRuntime
from devasya_api.voice.tickets import TicketStore, TicketStoreUnavailableError

logger = logging.getLogger("devasya_api.voice")
AUTH_TIMEOUT_S = 5.0
CLOSE_POLICY = 1008
CLOSE_UNAUTHORIZED = 4401
CLOSE_UNAVAILABLE = 1013


def origin_allowed(settings: Settings, origin: str | None) -> bool:
    allowed = settings.cors_allowed_origins
    if origin is None:
        # Browsers always send Origin; a missing one is a non-browser client whose only
        # credential is the single-use ticket. Production still demands it.
        return settings.app_env != "production"
    return "*" in allowed or origin in allowed


class StarletteTransport:
    """Send errors on a closed socket are swallowed; the read loop observes the disconnect."""

    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket

    async def send_text(self, data: str) -> None:
        if self._ws.application_state is WebSocketState.CONNECTED:
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_text(data)

    async def send_bytes(self, data: bytes) -> None:
        if self._ws.application_state is WebSocketState.CONNECTED:
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.send_bytes(data)

    async def close(self, code: int = 1000) -> None:
        if self._ws.application_state is WebSocketState.CONNECTED:
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                await self._ws.close(code=code)


async def _reject(websocket: WebSocket, code: int, error: str, message: str) -> None:
    with suppress(WebSocketDisconnect, RuntimeError, OSError):
        await websocket.send_text(
            json.dumps({"type": "error", "code": error, "message": message, "retryable": False})
        )
        await websocket.close(code=code)


async def _read_auth(websocket: WebSocket) -> str | None:
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT_S)
        data = json.loads(raw)
    except (TimeoutError, WebSocketDisconnect, RuntimeError, ValueError, KeyError):
        return None
    if not isinstance(data, dict) or data.get("type") != "auth":
        return None
    ticket = data.get("ticket")
    return ticket if isinstance(ticket, str) else None


async def handle_voice_socket(websocket: WebSocket) -> None:
    app = websocket.app
    settings: Settings = app.state.settings
    if not origin_allowed(settings, websocket.headers.get("origin")):
        await websocket.close(code=CLOSE_POLICY)  # rejected during the handshake (HTTP 403)
        return
    await websocket.accept()
    ticket = await _read_auth(websocket)
    if ticket is None:
        await _reject(websocket, CLOSE_UNAUTHORIZED, "unauthorized", "Authentication required.")
        return
    store = TicketStore(app.state.redis, settings.voice_ticket_ttl_seconds)
    try:
        claims = await store.redeem(ticket)
    except TicketStoreUnavailableError:
        await _reject(websocket, CLOSE_UNAVAILABLE, "voice_unavailable", "Voice is unavailable.")
        return
    if claims is None:
        await _reject(websocket, CLOSE_UNAUTHORIZED, "unauthorized", "Invalid or used ticket.")
        return
    providers = service.get_providers(app)
    if not providers.available:
        await _reject(websocket, CLOSE_UNAVAILABLE, "voice_not_configured", "Voice is unavailable.")
        return

    slots = SessionSlots(
        app.state.redis, settings.voice_max_sessions_per_user, settings.voice_max_sessions
    )
    await slots.extend(
        claims.user_id, claims.session_id, settings.voice_session_timeout_seconds + 60
    )
    meta: dict[str, Any] = await _load_session_meta(app, claims.session_id, claims.user_id)
    runtime = VoiceRuntime(
        transport=StarletteTransport(websocket),
        claims=claims,
        mode=meta["mode"],
        conversation_id=meta["conversation_id"],
        settings=settings,
        providers=providers,
        session_factory=app.state.session_factory,
        ask_deps=lambda: service.ask_deps(app),
        agent_port=service.agent_port(app),
        changeset_port=service.changeset_port(app),
        on_closed=lambda: slots.release(claims.user_id, claims.session_id),
    )
    registry = voice_registry(app)
    registry.add(runtime)
    reason = "socket_closed"
    try:
        # Closes the race between issuing the ticket and connecting: a member removed in
        # between never gets a live session. Later removals arrive through the watcher.
        if not await membership_check(app.state.session_factory)(
            claims.workspace_id, claims.user_id
        ):
            registry.discard(runtime)
            await _reject(websocket, CLOSE_POLICY, "access_revoked", "You no longer have access.")
            await runtime.shutdown("access_revoked")
            return
        await runtime.start()
        await _read_loop(websocket, runtime)
        if runtime.end_reason:
            reason = runtime.end_reason
    except asyncio.CancelledError:
        reason = "server_shutdown"
        raise
    except Exception as exc:  # noqa: BLE001
        reason = "error"
        logger.error("voice socket error", extra={"error_type": type(exc).__name__})  # noqa: TRY400
    finally:
        # Shielded: provider resources are released even when the server is shutting down.
        registry.discard(runtime)
        await asyncio.shield(runtime.shutdown(reason, failed=reason == "error"))


def voice_registry(app: Any) -> VoiceSessionRegistry:
    """The process-wide registry; starts the access watcher on first use."""
    registry: VoiceSessionRegistry | None = getattr(app.state, "voice_registry", None)
    if registry is None:
        registry = VoiceSessionRegistry()
        app.state.voice_registry = registry
    if getattr(app.state, "voice_access_watcher", None) is None:
        settings: Settings = app.state.settings
        watcher = VoiceAccessWatcher(
            registry,
            asyncpg_dsn(settings.database_url.get_secret_value()),
            membership_check(app.state.session_factory),
        )
        watcher.start()
        app.state.voice_access_watcher = watcher
    return registry


async def _load_session_meta(app: Any, session_id: Any, user_id: Any) -> dict[str, Any]:
    from sqlalchemy import select

    from devasya_api.ask.pipeline import tenant_transaction
    from devasya_api.db.models.voice import VoiceSession

    async with tenant_transaction(app.state.session_factory, user_id) as session:
        row = (
            await session.execute(
                select(VoiceSession.mode, VoiceSession.conversation_id).where(
                    VoiceSession.id == session_id
                )
            )
        ).one_or_none()
    if row is None:
        return {"mode": "ask", "conversation_id": None}
    return {"mode": row.mode, "conversation_id": row.conversation_id}


async def _read_loop(websocket: WebSocket, runtime: VoiceRuntime) -> None:
    closed = asyncio.ensure_future(runtime.closed.wait())
    try:
        while not runtime.closed.is_set():
            receive = asyncio.ensure_future(websocket.receive())
            done, _ = await asyncio.wait({receive, closed}, return_when=asyncio.FIRST_COMPLETED)
            if receive not in done:
                receive.cancel()
                return
            try:
                message = receive.result()
            except (WebSocketDisconnect, RuntimeError):
                return
            if message["type"] == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data is not None:
                runtime.on_audio(data)
            elif message.get("text") is not None:
                await runtime.on_text(message["text"])
    finally:
        closed.cancel()
