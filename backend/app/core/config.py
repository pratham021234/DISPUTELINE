from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "disputeline.db"


class Settings(BaseSettings):
    """Application configuration loaded from environment variables and optional .env file."""

    app_name: str = Field(default="disputeline-api", alias="APP_NAME")
    app_env: str = Field(default="development", alias="APP_ENV")
    database_url: str = Field(
        default=f"sqlite:///{DEFAULT_DB_PATH.as_posix()}",
        alias="DATABASE_URL",
    )
    frontend_origin: str = Field(default="http://localhost:5173", alias="FRONTEND_ORIGIN")
    transaction_date_tolerance_days: int = Field(
        default=7,
        alias="TRANSACTION_DATE_TOLERANCE_DAYS",
        ge=0,
        le=60,
    )
    transaction_min_match_score: Decimal = Field(
        default=Decimal("40.00"),
        alias="TRANSACTION_MIN_MATCH_SCORE",
    )
    transaction_max_candidates: int = Field(
        default=5,
        alias="TRANSACTION_MAX_CANDIDATES",
        ge=1,
        le=20,
    )
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_MODEL")
    gemini_timeout_seconds: float = Field(
        default=15.0,
        alias="GEMINI_TIMEOUT_SECONDS",
        gt=0,
        le=120.0,
    )
    orchestration_lease_seconds: float = Field(
        default=30.0,
        alias="ORCHESTRATION_LEASE_SECONDS",
        gt=0,
        le=300.0,
    )
    confirmation_ttl_seconds: float = Field(
        default=900.0,
        alias="CONFIRMATION_TTL_SECONDS",
        gt=0,
        le=86400.0,
    )
    ops_api_key: SecretStr | None = Field(default=None, alias="OPS_API_KEY")

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


settings = get_settings()
