"""Readiness domain service: runs dependency checks with a timeout and aggregates results."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class CheckFailedError(Exception):
    """Raised by a check to fail with a stable, non-sensitive error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class DependencyCheck(Protocol):
    """A single dependency probe. ``check`` returns normally on success and raises on failure."""

    name: str

    async def check(self) -> None: ...


class CheckResult(BaseModel):
    """Outcome of one dependency check. Never contains connection details."""

    name: str
    status: Literal["ok", "error"]
    latency_ms: float
    error_code: str | None = None


class ReadinessReport(BaseModel):
    """Aggregate readiness."""

    status: Literal["ok", "error"]
    checks: list[CheckResult]


async def _run_one(check: DependencyCheck, timeout_seconds: float) -> CheckResult:
    started = time.perf_counter()
    error_code: str | None = None
    try:
        async with asyncio.timeout(timeout_seconds):
            await check.check()
    except TimeoutError:
        error_code = "timeout"
    except CheckFailedError as exc:
        error_code = exc.code
    except Exception as exc:  # noqa: BLE001 - a probe must classify every failure, logged below
        # Only the class name is logged: driver messages can contain connection details.
        logger.warning(
            "readiness check failed", extra={"check": check.name, "error_type": type(exc).__name__}
        )
        error_code = "unavailable"
    latency = round((time.perf_counter() - started) * 1000, 2)
    return CheckResult(
        name=check.name,
        status="ok" if error_code is None else "error",
        latency_ms=latency,
        error_code=error_code,
    )


async def run_readiness(
    checks: Sequence[DependencyCheck], timeout_seconds: float
) -> ReadinessReport:
    """Run all checks concurrently, each bounded by ``timeout_seconds``."""
    results = await asyncio.gather(*(_run_one(c, timeout_seconds) for c in checks))
    ok = all(r.status == "ok" for r in results)
    return ReadinessReport(status="ok" if ok else "error", checks=list(results))
