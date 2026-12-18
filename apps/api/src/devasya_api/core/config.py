"""Application settings loaded from environment variables and an optional ``.env`` file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AppEnv = Literal["development", "test", "staging", "production"]

_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# Local docker compose placeholders only. Staging and production must set explicit values.
_DEV_DATABASE_URL = (
    "postgresql+asyncpg://devasya_app:devasya_app_dev_password@localhost:5433/devasya"
)
_DEV_MIGRATION_DATABASE_URL = (
    "postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/devasya"
)


class Settings(BaseSettings):
    """Typed configuration. Secrets use ``SecretStr`` so they never appear in repr or logs."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnv = "development"
    app_name: str = "devasya-api"
    app_version: str = "0.1.0"

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)

    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # Restricted application role (subject to row level security).
    database_url: SecretStr = SecretStr(_DEV_DATABASE_URL)
    # Owner role, used only by Alembic.
    migration_database_url: SecretStr = SecretStr(_DEV_MIGRATION_DATABASE_URL)
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")

    health_check_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def _validate_deployed_environments(self) -> Settings:
        if self.app_env not in ("staging", "production"):
            return self
        for origin in self.cors_allowed_origins:
            if origin == "*":
                raise ValueError("CORS_ALLOWED_ORIGINS must not contain '*' in staging/production")
            if urlsplit(origin).scheme != "https":
                raise ValueError("CORS_ALLOWED_ORIGINS must be https origins in staging/production")
        for name in ("database_url", "redis_url"):
            if name not in self.model_fields_set:
                raise ValueError(f"{name.upper()} must be set explicitly in staging/production")
        if (
            self.app_env == "production"
            and self.database_url.get_secret_value()
            == self.migration_database_url.get_secret_value()
        ):
            raise ValueError("DATABASE_URL and MIGRATION_DATABASE_URL must differ in production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return process-wide settings (cached)."""
    return Settings()
