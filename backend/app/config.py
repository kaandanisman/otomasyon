"""Application settings, read from environment / `.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://ofis:ofis@localhost:5432/ofis"
    test_database_url: str = "postgresql+psycopg://ofis:ofis@localhost:5432/ofis_test"
    redis_url: str = "redis://localhost:6379/0"
    # Comma separated in the environment: CORS_ORIGINS=http://a,http://b
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    storage_dir: Path = Path("./storage")
    anthropic_api_key: str = ""

    # Agents / board
    cards_dir: Path = REPO_ROOT / "agents" / "cards"
    lease_seconds: float = 30.0
    poll_interval_seconds: float = 1.0

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
