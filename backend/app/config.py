"""Application settings, read from environment / `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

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
    cors_origins: list[str] = ["http://localhost:5173"]
    storage_dir: Path = Path("./storage")
    anthropic_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
