"""ARQ worker for agent runs.

Run: ``uv run arq devasya_api.workers.agent_settings.AgentWorkerSettings`` (``make dev-agent``).

* Lifecycle and checkpoints use the ``devasya_worker`` role (``WORKER_DATABASE_URL``); every
  tool call opens its own transaction as the run's user through ``devasya_app``
  (``DATABASE_URL``) so row level security applies exactly as for the API.
* Startup verifies that the checkpoint schema matches the installed LangGraph saver; it never
  runs ``setup()`` (the migration owns the schema).
* A background sweeper re-enqueues runs whose worker died, whose job was never enqueued
  (Redis down) or whose approval resume was missed.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
import os
from typing import Any

from arq.connections import RedisSettings
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from devasya_api.agents.checkpoint import open_checkpointer
from devasya_api.agents.jobs import AgentSweeper, run_agent
from devasya_api.agents.queue import AgentQueue
from devasya_api.agents.runtime import AgentRuntime
from devasya_api.agents.store import RunStore
from devasya_api.agents.tooling import build_registry_and_services
from devasya_api.core.config import Settings, get_settings
from devasya_api.core.logging import configure_logging
from devasya_api.core.telemetry import init_telemetry, instrument_engine, shutdown_telemetry
from devasya_api.knowledge.providers import build_embedder, build_reranker
from devasya_api.llm.factory import build_llm_provider

logger = logging.getLogger("devasya_api.workers.agent")

_SWEEPER_STOP_TIMEOUT_SECONDS = 10.0


def sweep_interval(settings: Settings) -> float:
    return max(2.0, min(15.0, settings.agent_lease_seconds / 3))


def _apply_test_plugin(ctx: dict[str, Any], settings: Settings) -> None:
    """Test-only seam: ``AGENT_TEST_PLUGIN=package.module`` (honoured only when
    ``APP_ENV=test``) may replace the LLM provider and tool registry with scripted fakes.
    It lets the crash-recovery test run the real worker process without a live provider."""
    name = os.environ.get("AGENT_TEST_PLUGIN")
    if not name:
        return
    if settings.app_env != "test":
        raise RuntimeError("AGENT_TEST_PLUGIN is only honoured when APP_ENV=test")
    importlib.import_module(name).install(ctx)


async def startup(ctx: dict[str, Any]) -> None:
    settings: Settings = ctx.get("settings") or get_settings()
    configure_logging(settings.log_level, settings.log_format)
    init_telemetry(settings, service_name="devasya-agent-worker")
    worker_engine = create_async_engine(
        settings.worker_database_url.get_secret_value(), pool_pre_ping=True
    )
    app_engine = create_async_engine(settings.database_url.get_secret_value(), pool_pre_ping=True)
    instrument_engine(worker_engine)
    instrument_engine(app_engine)
    worker_sessions = async_sessionmaker(worker_engine, expire_on_commit=False)
    app_sessions = async_sessionmaker(app_engine, expire_on_commit=False)
    pool, saver = await open_checkpointer(settings, max_size=settings.agent_concurrency + 2)
    embedder = build_embedder(settings)
    reranker = build_reranker(settings)
    llm = build_llm_provider(settings)
    registry, services = build_registry_and_services(
        settings=settings,
        session_factory=app_sessions,
        embedder=embedder,
        reranker=reranker,
        llm=llm,
        llm_provider=llm,
        redis=ctx["redis"],
    )
    ctx.update(
        settings=settings,
        agent_llm_provider=llm,
        agent_registry=registry,
        agent_tool_services=services,
    )
    _apply_test_plugin(ctx, settings)
    # M9: bound to this worker's queue, so it never claims or sweeps runs that another
    # environment (for example the e2e suite) created in the same database.
    store = RunStore(
        worker_sessions,
        lease_seconds=settings.agent_lease_seconds,
        approval_ttl_hours=settings.agent_approval_ttl_hours,
        queue_name=settings.agent_queue_name,
        resume_min_seconds=settings.agent_resume_min_seconds,
        queued_max_age_hours=settings.agent_queued_max_age_hours,
    )
    queue = AgentQueue(ctx["redis"], settings.agent_queue_name)
    runtime = AgentRuntime(
        settings=settings,
        store=store,
        app_sessions=app_sessions,
        registry=ctx["agent_registry"],
        tool_services=ctx["agent_tool_services"],
        llm_provider=ctx["agent_llm_provider"],
        checkpointer=saver,
    )
    stop = asyncio.Event()
    ctx.update(
        agent_runtime=runtime,
        agent_pool=pool,
        agent_engines=(worker_engine, app_engine),
    )
    if settings.agent_sweeper_enabled:
        sweeper = AgentSweeper(store, queue, interval_seconds=sweep_interval(settings))
        ctx.update(
            sweeper_stop=stop,
            sweeper_task=asyncio.create_task(sweeper.run(stop), name="agent-sweeper"),
        )
    else:
        logger.warning(
            "agent sweeper disabled: interrupted runs are not recovered automatically",
            extra={"queue": settings.agent_queue_name},
        )
    logger.info(
        "agent worker started",
        extra={"queue": settings.agent_queue_name, "sweeper": settings.agent_sweeper_enabled},
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    if "sweeper_stop" in ctx:  # startup may have failed part-way
        ctx["sweeper_stop"].set()
        task: asyncio.Task[None] = ctx["sweeper_task"]
        try:
            await asyncio.wait_for(task, _SWEEPER_STOP_TIMEOUT_SECONDS)
        except TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    if "agent_pool" in ctx:
        await ctx["agent_pool"].close()
    for engine in ctx.get("agent_engines", ()):
        await engine.dispose()
    shutdown_telemetry()
    logger.info("agent worker stopped")


_settings = get_settings()


class AgentWorkerSettings:
    """Read by the ``arq`` CLI."""

    functions = [run_agent]  # noqa: RUF012 - ARQ reads class attributes
    queue_name = _settings.agent_queue_name
    redis_settings = RedisSettings.from_dsn(_settings.redis_url.get_secret_value())
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = _settings.agent_concurrency
    # The run enforces its own deadline (AGENT_TIMEOUT_SECONDS); ARQ's is a backstop.
    job_timeout = int(_settings.agent_timeout_seconds) + 120
    keep_result = 0
    max_tries = 3
    job_completion_wait = 20
    health_check_interval = 30
