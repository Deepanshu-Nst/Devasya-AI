"""API v1 status endpoint consumed by the web app."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from devasya_api.api.dependencies import SettingsDep

router = APIRouter(prefix="/health", tags=["v1"])


class V1HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str


@router.get("", response_model=V1HealthResponse)
async def v1_health(settings: SettingsDep) -> V1HealthResponse:
    """API v1 status."""
    return V1HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )
