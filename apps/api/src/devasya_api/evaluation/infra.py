"""Database engines for scratch databases, environment facts and process memory."""

from __future__ import annotations

import os
import platform
import resource
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from devasya_ml.evaluation.report import Environment
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from devasya_api.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[5]
# Local placeholder credential from .env.example (the collab role writes the projection).
_COLLAB_URL = (
    "postgresql+asyncpg://devasya_collab:devasya_collab_dev_password@localhost:5433/devasya"
)
HARDWARE = "Apple M3, 8 GB unified memory"


def scratch_database_name(name: str) -> str:
    if not name.startswith("devasya_tmp_"):
        raise ValueError("evaluations only run against devasya_tmp_* scratch databases")
    return name


def _with_database(url: str, database: str) -> str:
    return make_url(url).set(database=database).render_as_string(hide_password=False)


@dataclass
class Engines:
    """App (RLS), worker and collab engines on one scratch database."""

    database: str
    app: AsyncEngine
    worker: AsyncEngine
    collab: AsyncEngine

    def app_sessions(self) -> async_sessionmaker:  # type: ignore[type-arg]
        return async_sessionmaker(self.app, expire_on_commit=False)

    def worker_sessions(self) -> async_sessionmaker:  # type: ignore[type-arg]
        return async_sessionmaker(self.worker, expire_on_commit=False)

    async def dispose(self) -> None:
        for engine in (self.app, self.worker, self.collab):
            await engine.dispose()


def make_engines(settings: Settings, database: str) -> Engines:
    scratch_database_name(database)
    collab = os.environ.get("EVAL_COLLAB_DATABASE_URL", _COLLAB_URL)
    return Engines(
        database=database,
        app=create_async_engine(
            _with_database(settings.database_url.get_secret_value(), database), hide_parameters=True
        ),
        worker=create_async_engine(
            _with_database(settings.worker_database_url.get_secret_value(), database),
            hide_parameters=True,
        ),
        collab=create_async_engine(_with_database(collab, database), hide_parameters=True),
    )


def _git(*args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def git_state() -> tuple[str, bool]:
    return _git("rev-parse", "HEAD") or "0000000", bool(_git("status", "--porcelain"))


def environment() -> Environment:
    sha, dirty = git_state()
    torch_version: str | None = None
    with suppress(ImportError):
        import torch

        torch_version = torch.__version__
    return Environment(
        hardware=HARDWARE,
        os=f"{platform.system()} {platform.release()} {platform.machine()}",
        python=platform.python_version(),
        torch=torch_version,
        git_sha=sha,
        git_dirty=dirty,
    )


def peak_rss_mb() -> float:
    """Peak resident set size of this process (macOS reports bytes, Linux kilobytes)."""
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)


def current_rss_mb() -> float:
    result = subprocess.run(  # noqa: S603
        ["ps", "-o", "rss=", "-p", str(os.getpid())],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return round(int(result.stdout.strip()) / 1024, 1)
    except ValueError:
        return 0.0
