"""Application factory. Run with ``uvicorn devasya_api.main:app``."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from devasya_api.agents.queue import AgentQueue
from devasya_api.agents.ratelimit import AgentRateLimiter
from devasya_api.api.routes import health
from devasya_api.api.v1.router import router as v1_router
from devasya_api.ask.ratelimit import FixedWindowRateLimiter
from devasya_api.ask.titles import cancel_titles
from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings, get_settings
from devasya_api.core.errors import register_exception_handlers
from devasya_api.core.logging import configure_logging
from devasya_api.core.telemetry import init_telemetry, instrument_engine
from devasya_api.db.engine import create_engine
from devasya_api.db.session import create_session_factory
from devasya_api.knowledge.providers import (
    AsyncEmbedder,
    AsyncReranker,
    build_embedder,
    build_reranker,
)
from devasya_api.llm.factory import build_llm_provider
from devasya_api.mcp.server import mount_mcp_server
from devasya_api.middleware.request_id import RequestIdMiddleware
from devasya_api.voice.ports import ServiceAgentPort, ServiceChangesetPort
from devasya_api.web.service import build_web_search

_logger = logging.getLogger("devasya_api.startup")


async def _warm_models(embedder: AsyncEmbedder | None, reranker: AsyncReranker | None) -> None:
    started = time.perf_counter()
    try:
        if embedder is not None:
            await embedder.load()
            await embedder.embed_query("warm-up")
        if reranker is not None:
            await reranker.load()
            # A full-size batch: the first real query reranks ~30 candidates, and a single
            # pair does not warm the batched kernels (first search measured 1.9 s before).
            await reranker.score("warm-up query", [f"warm-up passage {i}" for i in range(30)])
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - warm-up is best effort; first use retries
        _logger.warning("model warm-up failed", extra={"error_class": type(exc).__name__})
        return
    _logger.info("models warmed up", extra={"seconds": round(time.perf_counter() - started, 2)})


def _log_disabled_capabilities(settings: Settings, llm_ready: bool) -> None:
    """M9: say at startup which user-facing capabilities this configuration disables.

    Names settings only, never values. ``GET /workspaces/{id}/capabilities`` reports the
    same to the UI, and ``make doctor`` checks it from the command line.
    """
    secret = settings.collab_internal_secret
    problems: list[str] = []
    if not llm_ready:
        problems.append("Ask and agents are unavailable: LLM_PROVIDER is disabled")
    if secret is None or len(secret.get_secret_value()) < 32:
        problems.append(
            "Capture, the sample workspace and agent page edits are unavailable: "
            "COLLAB_INTERNAL_SECRET is not set (run `make dev-secrets`)"
        )
    if settings.embedding_provider == "disabled":
        problems.append("Semantic search is unavailable: EMBEDDING_PROVIDER is disabled")
    if "disabled" in (settings.voice_asr_provider, settings.voice_tts_provider):
        problems.append("Talk is unavailable: VOICE_ASR_PROVIDER/VOICE_TTS_PROVIDER disabled")
    if settings.mcp_encryption_keys is None:
        problems.append(
            "External MCP servers with credentials cannot be added: MCP_ENCRYPTION_KEYS unset"
        )
    for problem in problems:
        _logger.warning("capability unavailable: %s", problem)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Engine and Redis clients connect lazily; startup does not require them to be up.
        engine = create_engine(settings)
        instrument_engine(engine)
        redis: Redis = Redis.from_url(settings.redis_url.get_secret_value())
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.redis = redis
        app.state.ask_rate_limiter = FixedWindowRateLimiter(redis)
        # Agent runs: ARQ enqueue (lazy connection), rate limit, and the hook the changeset
        # service calls once the last pending changeset of a run was decided.
        app.state.agent_queue = AgentQueue.from_redis(redis, settings.agent_queue_name)
        app.state.agent_rate_limiter = AgentRateLimiter(redis)
        app.state.on_run_decided = app.state.agent_queue.on_run_decided
        _log_disabled_capabilities(settings, app.state.llm_provider is not None)
        warmup: asyncio.Task[None] | None = None
        if settings.model_warmup:
            # Load local models in the background so the first search/Ask does not pay the
            # model load. Startup and readiness never wait for it.
            warmup = asyncio.create_task(
                _warm_models(app.state.embedder, app.state.reranker), name="model-warmup"
            )
        try:
            async with contextlib.AsyncExitStack() as stack:
                mcp_runtime = getattr(app.state, "mcp_runtime", None)
                if mcp_runtime is not None:
                    # The SDK's Streamable HTTP session manager owns a task group.
                    await stack.enter_async_context(mcp_runtime.run())
                yield
        finally:
            await cancel_titles()
            if warmup is not None and not warmup.done():
                warmup.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await warmup
            watcher = getattr(app.state, "voice_access_watcher", None)
            if watcher is not None:
                await watcher.stop()
                app.state.voice_access_watcher = None
            voice = getattr(app.state, "voice_providers", None)
            if voice is not None:
                await voice.aclose()
            await redis.aclose()
            await engine.dispose()

    app = FastAPI(
        title="Devasya API",
        version=settings.app_version,
        lifespan=lifespan,
        docs_url=None if settings.app_env == "production" else "/docs",
        redoc_url=None,
        openapi_url=None if settings.app_env == "production" else "/openapi.json",
    )
    app.state.settings = settings
    app.state.auth_verifier = build_auth_verifier(settings)
    # Providers are built without loading models (no torch import at startup); the model
    # loads on first use. ``None`` means disabled.
    app.state.embedder = build_embedder(settings)
    app.state.reranker = build_reranker(settings)
    # ``None`` = LLM disabled: Ask answers 503 llm_not_configured and creates nothing.
    app.state.llm_provider = build_llm_provider(settings)
    # ``None`` = web search disabled (or a keyed provider without WEB_SEARCH_API_KEY).
    app.state.web_search = build_web_search(settings)
    # Voice DELEGATE and spoken approval go through the real agent and changeset services.
    app.state.voice_agent_port = ServiceAgentPort(app)
    app.state.voice_changeset_port = ServiceChangesetPort(app)

    register_exception_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials="*" not in settings.cors_allowed_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    # Added last so it is outermost: request ids and access logs cover CORS responses too.
    app.add_middleware(RequestIdMiddleware)

    app.include_router(health.router)
    app.include_router(v1_router)
    mount_mcp_server(app, settings)
    init_telemetry(settings, app=app)
    return app


app = create_app()
