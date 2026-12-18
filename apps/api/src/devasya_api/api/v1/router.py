"""Aggregates all v1 routes under ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from devasya_api.api.v1 import health

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
