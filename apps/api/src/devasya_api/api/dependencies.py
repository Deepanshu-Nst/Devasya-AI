"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated

from fastapi import Depends, Request

from devasya_api.core.config import Settings
from devasya_api.services.health import DependencyCheck
from devasya_api.services.health_checks import PostgresCheck, RedisCheck, VectorExtensionCheck


def get_app_settings(request: Request) -> Settings:
    """Settings attached to the app by ``create_app``."""
    settings: Settings = request.app.state.settings
    return settings


def get_health_checks(request: Request) -> Sequence[DependencyCheck]:
    """Readiness checks built from the lifespan-owned engine and Redis client."""
    state = request.app.state
    return [
        PostgresCheck(state.engine),
        VectorExtensionCheck(state.engine),
        RedisCheck(state.redis),
    ]


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HealthChecksDep = Annotated[Sequence[DependencyCheck], Depends(get_health_checks)]
