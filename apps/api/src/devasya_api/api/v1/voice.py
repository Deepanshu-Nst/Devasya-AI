"""Voice HTTP endpoints and the WebSocket route (contract section 7)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, WebSocket
from pydantic import BaseModel, ConfigDict

from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError
from devasya_api.domain.roles import Permission
from devasya_api.services import conversations
from devasya_api.services.access import require_permission
from devasya_api.voice import service, store
from devasya_api.voice.limits import SessionSlots, check_session_rate
from devasya_api.voice.tickets import TicketClaims, TicketStore, TicketStoreUnavailableError
from devasya_api.voice.ws import handle_voice_socket

http_router = APIRouter(prefix="/workspaces/{workspace_id}/voice", tags=["voice"])
ws_router = APIRouter(tags=["voice"])
router = APIRouter()


class VoiceNotConfiguredError(AppError):
    code = "voice_not_configured"
    status_code = 503

    def __init__(self, missing: list[str]) -> None:
        super().__init__("Voice is not configured.", details=missing or None)


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["ask", "delegate"] = "ask"
    conversation_id: UUID | None = None


class ASRConfig(BaseModel):
    provider: str
    model: str
    streaming_partials: bool
    fake: bool = False


class TTSConfig(BaseModel):
    provider: str
    voices: list[str]
    sample_rate: int
    fake: bool = False


class VoiceConfig(BaseModel):
    available: bool
    asr: ASRConfig | None
    tts: TTSConfig | None
    vad: str
    missing: list[str]


class AudioIn(BaseModel):
    encoding: str = "pcm_s16le"
    sample_rate: int = 16000
    channels: int = 1
    frame_ms: int = 20


class AudioOut(BaseModel):
    encoding: str = "pcm_s16le"
    sample_rate: int
    channels: int = 1


class SessionCreated(BaseModel):
    session_id: UUID
    ticket: str
    ws_url: str
    expires_at: datetime
    audio_in: AudioIn
    audio_out: AudioOut


@http_router.get("/config", response_model=VoiceConfig)
async def voice_config(
    workspace_id: UUID, request: Request, principal: PrincipalDep
) -> VoiceConfig:
    app = request.app
    async with tenant_transaction(app.state.session_factory, principal.user_id) as session:
        await require_permission(
            session, principal.user_id, workspace_id, Permission.READ_WORKSPACE
        )
    providers = service.get_providers(app)
    asr_cfg: ASRConfig | None = None
    tts_cfg: TTSConfig | None = None
    if providers.asr is not None:
        asr_cfg = ASRConfig(
            provider=providers.asr.name,
            model=providers.asr.model,
            streaming_partials=providers.asr.streaming_partials,
            fake=providers.asr.name == "fake",
        )
    if providers.tts is not None:
        voices = await asyncio.to_thread(providers.tts.voices)
        tts_cfg = TTSConfig(
            provider=providers.tts.name,
            voices=voices,
            sample_rate=providers.tts.sample_rate,
            fake=providers.tts.name == "fake",
        )
    return VoiceConfig(
        available=providers.available,
        asr=asr_cfg,
        tts=tts_cfg,
        vad=providers.vad.name,
        missing=providers.missing(),
    )


@http_router.post("/sessions", status_code=201, response_model=SessionCreated)
async def create_session(
    workspace_id: UUID, body: SessionCreate, request: Request, principal: PrincipalDep
) -> SessionCreated:
    app = request.app
    state: Any = app.state
    settings: Settings = state.settings
    async with tenant_transaction(state.session_factory, principal.user_id) as session:
        await conversations.assert_can_ask(
            session, principal.user_id, workspace_id, body.conversation_id
        )
    providers = service.get_providers(app)
    if not providers.configured or not providers.available:
        raise VoiceNotConfiguredError(providers.missing())
    await check_session_rate(state.redis, principal.user_id, settings.voice_rate_limit_per_minute)

    session_id = uuid4()
    slots = SessionSlots(
        state.redis, settings.voice_max_sessions_per_user, settings.voice_max_sessions
    )
    # Until the socket redeems the ticket, the slot lives only as long as the ticket: a client
    # that never connects (network, proxy, blocked upgrade) cannot hold slots for 15 minutes.
    # The socket extends the slot to the full session lifetime once it is authenticated.
    await slots.acquire(principal.user_id, session_id, settings.voice_ticket_ttl_seconds + 15)
    try:
        assert providers.asr is not None and providers.tts is not None  # noqa: PT018, S101
        await store.create_row(
            state.session_factory,
            session_id=session_id,
            user_id=principal.user_id,
            workspace_id=workspace_id,
            conversation_id=body.conversation_id,
            mode=body.mode,
            asr_provider=providers.asr.name,
            tts_provider=providers.tts.name,
        )
        exp = principal.claims.get("exp")
        ticket = await TicketStore(state.redis, settings.voice_ticket_ttl_seconds).issue(
            TicketClaims(
                principal.user_id,
                workspace_id,
                session_id,
                float(exp) if isinstance(exp, int | float) else None,
            )
        )
    except TicketStoreUnavailableError:
        await slots.release(principal.user_id, session_id)
        raise AppError(
            "Voice is temporarily unavailable.", code="voice_unavailable", status_code=503
        ) from None
    except BaseException:
        await slots.release(principal.user_id, session_id)
        raise
    scheme = "wss" if request.url.scheme == "https" else "ws"
    return SessionCreated(
        session_id=session_id,
        ticket=ticket,
        ws_url=f"{scheme}://{request.url.netloc}/api/v1/voice/ws",
        expires_at=datetime.now(UTC) + timedelta(seconds=settings.voice_ticket_ttl_seconds),
        audio_in=AudioIn(),
        audio_out=AudioOut(sample_rate=providers.tts.sample_rate),
    )


@ws_router.websocket("/voice/ws")
async def voice_ws(websocket: WebSocket) -> None:
    await handle_voice_socket(websocket)


router.include_router(http_router)
router.include_router(ws_router)
