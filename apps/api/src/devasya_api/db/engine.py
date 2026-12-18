"""Async engine construction."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from devasya_api.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the application engine (restricted ``DATABASE_URL`` role, not the migrator)."""
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
    )
