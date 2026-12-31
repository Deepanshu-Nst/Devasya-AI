"""Worker readiness: database, Redis and relay state.

``python -m devasya_api.workers.readiness`` exits 0 when the worker's dependencies answer
and 1 otherwise (for container or Fly health checks). The in-process
:func:`check_readiness` also reports whether the relay's last poll succeeded.
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass, field

from arq.connections import ArqRedis, RedisSettings, create_pool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from devasya_api.core.config import Settings, get_settings
from devasya_api.workers.relay import RelayHealth


@dataclass(frozen=True, slots=True)
class Readiness:
    ready: bool
    failing: list[str] = field(default_factory=list)


async def check_readiness(
    sessions: async_sessionmaker[AsyncSession],
    redis: ArqRedis,
    relay_health: RelayHealth | None = None,
    *,
    timeout: float = 2.0,  # noqa: ASYNC109
) -> Readiness:
    """Probe each dependency. Reports names of failing parts, never error details."""
    failing: list[str] = []

    async def database() -> None:
        async with sessions() as session:
            await session.execute(text("SELECT 1"))

    for name, probe in (("postgres", database), ("redis", redis.ping)):
        try:
            await asyncio.wait_for(probe(), timeout)
        except Exception:  # noqa: BLE001 - any failure means "not ready"
            failing.append(name)
    if relay_health is not None and not relay_health.healthy:
        failing.append("relay")
    return Readiness(ready=not failing, failing=failing)


async def _probe(settings: Settings) -> Readiness:
    engine = create_async_engine(settings.worker_database_url.get_secret_value())
    redis = await create_pool(
        RedisSettings.from_dsn(settings.redis_url.get_secret_value()),
        retry=0,
    )
    try:
        return await check_readiness(async_sessionmaker(engine), redis)
    finally:
        await redis.aclose()
        await engine.dispose()


def main() -> int:
    try:
        result = asyncio.run(_probe(get_settings()))
    except Exception:  # noqa: BLE001
        print("not ready: redis")
        return 1
    print("ready" if result.ready else f"not ready: {', '.join(result.failing)}")
    return 0 if result.ready else 1


if __name__ == "__main__":
    sys.exit(main())
