"""ARQ worker settings and lifecycle.

Run: ``uv run arq devasya_api.workers.settings.WorkerSettings``

The worker connects as ``devasya_worker`` (``WORKER_DATABASE_URL``). The outbox relay runs
as a background task inside the worker process; handlers run as ARQ jobs.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from devasya_api.core.config import Settings, get_settings
from devasya_api.core.logging import configure_logging
from devasya_api.core.telemetry import init_telemetry, instrument_engine, shutdown_telemetry
from devasya_api.knowledge.providers import build_embedder
from devasya_api.safety.retention import run_retention
from devasya_api.workers.events import default_handlers
from devasya_api.workers.graph_jobs import run_graph_merges
from devasya_api.workers.jobs import process_outbox_event
from devasya_api.workers.relay import OutboxRelay

logger = logging.getLogger("devasya_api.workers")

_RELAY_STOP_TIMEOUT_SECONDS = 10.0


async def startup(ctx: dict[str, Any]) -> None:
    """Create the worker's engine, handler registry and relay task."""
    settings: Settings = ctx.get("settings") or get_settings()
    configure_logging(settings.log_level, settings.log_format)
    init_telemetry(settings, service_name="devasya-worker")
    # Engine creation follows telemetry init so SQLAlchemy instrumentation covers it.
    engine = create_async_engine(
        settings.worker_database_url.get_secret_value(), pool_pre_ping=True
    )
    instrument_engine(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    # The embedding model loads here, once, so the first indexed page does not pay for it.
    embedder = build_embedder(settings)
    if embedder is not None:
        await embedder.load()
    relay = OutboxRelay(factory, ctx["redis"], settings, scope=ctx.get("relay_scope"))
    stop = asyncio.Event()
    ctx.update(
        settings=settings,
        engine=engine,
        session_factory=factory,
        embedder=embedder,
        handlers=ctx.get("handlers") or default_handlers(embedder=embedder, settings=settings),
        relay=relay,
        relay_stop=stop,
        relay_task=asyncio.create_task(relay.run(stop), name="outbox-relay"),
    )
    logger.info("worker started", extra={"queue": settings.arq_queue_name})


async def shutdown(ctx: dict[str, Any]) -> None:
    """Stop the relay, dispose the engine. In-flight jobs were already awaited or cancelled
    by ARQ; unacknowledged events stay claimed and are reclaimed after the lease."""
    ctx["relay_stop"].set()
    task: asyncio.Task[None] = ctx["relay_task"]
    try:
        await asyncio.wait_for(task, _RELAY_STOP_TIMEOUT_SECONDS)
    except TimeoutError:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    await ctx["engine"].dispose()
    shutdown_telemetry()
    logger.info("worker stopped")


_settings = get_settings()


class WorkerSettings:
    """Read by the ``arq`` CLI."""

    functions = [process_outbox_event]  # noqa: RUF012 - ARQ reads class attributes
    # Knowledge graph: execute merge candidates approved by an editor, once a minute.
    # Data retention (RETENTION_*_DAYS): delete expired audit/voice/security rows, daily.
    cron_jobs = [  # noqa: RUF012
        cron(run_graph_merges, second=7, timeout=60),
        cron(run_retention, hour=3, minute=17, second=0, timeout=300, unique=True),
    ]
    queue_name = _settings.arq_queue_name
    redis_settings = RedisSettings.from_dsn(_settings.redis_url.get_secret_value())
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 10
    job_timeout = 120
    # Results are not kept: the database is the source of truth, and a kept result would
    # make ARQ refuse to re-enqueue the same deterministic job id for a retry.
    keep_result = 0
    max_tries = 5
    # On SIGINT/SIGTERM, running jobs get this long to finish before they are cancelled
    # (their transaction rolls back and the event stays claimed until the lease expires).
    job_completion_wait = 20
    health_check_interval = 30
