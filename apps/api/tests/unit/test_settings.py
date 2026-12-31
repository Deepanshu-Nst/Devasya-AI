from __future__ import annotations

import pytest
from pydantic import ValidationError

from devasya_api.core.config import Settings

DB = "postgresql+asyncpg://app:pw-a@db/x"
MIG = "postgresql+asyncpg://mig:pw-b@db/x"


def _prod(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "production",
        "cors_allowed_origins": "https://app.example.com",
        "database_url": DB,
        "migration_database_url": MIG,
        "redis_url": "redis://redis:6379/0",
        "supabase_url": "https://project-ref.supabase.co",
        "worker_database_url": "postgresql+asyncpg://worker:pw-w@db:5432/devasya",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.app_env == "development"
    assert s.cors_allowed_origins == ["http://localhost:3000"]
    assert s.health_check_timeout_seconds == 2.0


def test_cors_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://a.test, http://b.test")
    assert Settings(_env_file=None).cors_allowed_origins == ["http://a.test", "http://b.test"]


def test_production_valid() -> None:
    assert _prod().app_env == "production"


def test_production_rejects_wildcard() -> None:
    with pytest.raises(ValidationError, match="must not contain"):
        _prod(cors_allowed_origins="*")


def test_production_rejects_http_origin() -> None:
    with pytest.raises(ValidationError, match="https"):
        _prod(cors_allowed_origins="http://app.example.com")


def test_production_rejects_identical_db_urls() -> None:
    with pytest.raises(ValidationError, match="must differ"):
        _prod(migration_database_url=DB)


def test_staging_requires_explicit_database_and_redis() -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        Settings(_env_file=None, app_env="staging", cors_allowed_origins="https://a.test")


def test_secrets_not_in_repr() -> None:
    s = _prod()
    assert "pw-a" not in repr(s)
    assert "pw-b" not in repr(s)
    assert "pw-a" not in str(s.model_dump())
