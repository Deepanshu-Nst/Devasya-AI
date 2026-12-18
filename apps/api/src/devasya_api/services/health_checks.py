"""Concrete dependency checks for PostgreSQL, the pgvector extension and Redis."""

from __future__ import annotations

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from devasya_api.services.health import CheckFailedError


class PostgresCheck:
    """``SELECT 1`` through the application engine."""

    name = "postgres"

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def check(self) -> None:
        async with self._engine.connect() as conn:
            await conn.execute(text("SELECT 1"))


class VectorExtensionCheck:
    """Verifies the ``vector`` extension is installed (pg_extension)."""

    name = "pgvector"

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def check(self) -> None:
        async with self._engine.connect() as conn:
            result = await conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
            if result.first() is None:
                raise CheckFailedError("extension_missing")


class RedisCheck:
    """Redis ``PING``."""

    name = "redis"

    def __init__(self, client: Redis) -> None:
        self._client = client

    async def check(self) -> None:
        await self._client.ping()
