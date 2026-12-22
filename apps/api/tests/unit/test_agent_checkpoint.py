"""The checkpoint schema contract: migration 0006, the saver and our constant agree."""

from __future__ import annotations

import re
from pathlib import Path

from langgraph.checkpoint.postgres.base import BasePostgresSaver

from devasya_api.agents.checkpoint import (
    CHECKPOINT_SCHEMA,
    CHECKPOINT_SCHEMA_VERSIONS,
    psycopg_conninfo,
    verify_saver_version,
)

API_DIR = Path(__file__).resolve().parents[2]


def test_constant_matches_migration_and_installed_saver() -> None:
    migration = next((API_DIR / "migrations" / "versions").glob("0006_*.py")).read_text()
    match = re.search(r"^CHECKPOINT_SCHEMA_VERSIONS = (\d+)$", migration, re.MULTILINE)
    assert match is not None
    assert int(match.group(1)) == CHECKPOINT_SCHEMA_VERSIONS
    assert len(BasePostgresSaver.MIGRATIONS) == CHECKPOINT_SCHEMA_VERSIONS
    verify_saver_version()


def test_setup_is_never_called_by_the_agent_code() -> None:
    """The migration owns the schema; the worker role has no DDL privileges."""
    offenders = [
        str(path.relative_to(API_DIR))
        for folder in ("src/devasya_api/agents", "src/devasya_api/workers")
        for path in (API_DIR / folder).rglob("*.py")
        if re.search(r"^\s*(await\s+)?[\w.]*\.setup\(", path.read_text(), re.MULTILINE)
    ]
    assert offenders == []


def test_conninfo_is_a_psycopg_url_with_the_worker_credentials() -> None:
    url = "postgresql+asyncpg://devasya_worker:s3cr%40t@db.internal:5433/devasya"
    info = psycopg_conninfo(url)
    assert info.startswith("postgresql://devasya_worker:")
    assert "asyncpg" not in info
    assert info.endswith("@db.internal:5433/devasya")
    assert CHECKPOINT_SCHEMA == "agent_checkpoint"
