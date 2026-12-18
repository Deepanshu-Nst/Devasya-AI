"""Liveness and readiness probes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from devasya_api.api.dependencies import HealthChecksDep, SettingsDep
from devasya_api.services.health import ReadinessReport, run_readiness

router = APIRouter(prefix="/health", tags=["health"])


class LiveResponse(BaseModel):
    status: str


@router.get("/live", response_model=LiveResponse)
async def live() -> LiveResponse:
    """Process liveness. Performs no dependency checks."""
    return LiveResponse(status="ok")


@router.get("/ready", response_model=ReadinessReport, responses={503: {"model": ReadinessReport}})
async def ready(checks: HealthChecksDep, settings: SettingsDep) -> JSONResponse:
    """Readiness: PostgreSQL, pgvector extension and Redis. 503 if any check fails."""
    report = await run_readiness(checks, settings.health_check_timeout_seconds)
    return JSONResponse(
        status_code=200 if report.status == "ok" else 503,
        content=report.model_dump(exclude_none=True),
    )
