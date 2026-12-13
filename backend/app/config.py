"""Application settings, read from environment / `.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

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

    # LLM runtime (docs/TASARIM.md §5.3). `fake`: claude cards run their `fake` block
    # instead of calling the API (development without a key, e2e tests).
    llm_mode: Literal["live", "fake"] = "live"
    default_model: str = "claude-opus-5-5"
    llm_max_tokens: int = 16_000
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"

    # The prompt bar creates one task with this capability (the Proje Müdürü plans it).
    prompt_capability: str = "plan.decompose"

    # Plan limits for tasks created by agents (Proje Müdürü).
    max_tasks_per_plan: int = 25
    max_tasks_per_project: int = 200
    max_task_depth: int = 3

    @field_validator("storage_dir")
    @classmethod
    def _storage_under_repo(cls, value: Path) -> Path:
        # Relative paths mean the repository root, whichever directory a process starts in.
        return value if value.is_absolute() else (REPO_ROOT / value).resolve()

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
