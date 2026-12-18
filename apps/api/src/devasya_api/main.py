"""Application factory. Run with ``uvicorn devasya_api.main:app``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from devasya_api.api.routes import health
from devasya_api.api.v1.router import router as v1_router
from devasya_api.core.config import Settings, get_settings
from devasya_api.core.errors import register_exception_handlers
from devasya_api.core.logging import configure_logging
from devasya_api.db.engine import create_engine
from devasya_api.db.session import create_session_factory
from devasya_api.middleware.request_id import RequestIdMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Engine and Redis clients connect lazily; startup does not require them to be up.
        engine = create_engine(settings)
        redis: Redis = Redis.from_url(settings.redis_url.get_secret_value())
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.redis = redis
        try:
            yield
        finally:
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
    return app


app = create_app()
