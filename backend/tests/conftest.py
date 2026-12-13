"""Shared fixtures. Tests run against TEST_DATABASE_URL, never the dev database."""

import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text

from app.agents.cards import AgentRegistry, load_registry
from app.agents.worker import Worker
from app.board.service import Board
from app.config import get_settings
from app.db import get_engine, get_sessionmaker
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
FIXTURE_CARDS = Path(__file__).parent / "fixtures" / "cards"
TABLES = (
    "projects, tasks, events, approvals, project_file_revisions, uploads, artifacts, price_entries"
)


def make_alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session", autouse=True)
def _use_test_database() -> Iterator[None]:
    mp = pytest.MonkeyPatch()
    # setenv also reaches worker subprocesses started by tests.
    mp.setenv("DATABASE_URL", get_settings().test_database_url)
    mp.setenv("STORAGE_DIR", tempfile.mkdtemp(prefix="ofis-test-storage-"))
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    command.upgrade(make_alembic_config(), "head")
    yield
    get_engine().dispose()
    mp.undo()
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    yield
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))


@pytest.fixture
def alembic_config() -> Config:
    return make_alembic_config()


@pytest.fixture
def engine() -> Engine:
    return create_engine(get_settings().database_url)


@pytest.fixture
def board() -> Board:
    return Board(get_sessionmaker())


@pytest.fixture
def registry() -> AgentRegistry:
    return load_registry(FIXTURE_CARDS)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(cards_dir=FIXTURE_CARDS)) as c:
        yield c


def write_card(cards_dir: Path, **fields: Any) -> Path:
    cards_dir.mkdir(parents=True, exist_ok=True)
    path = cards_dir / f"{fields['id']}.yaml"
    path.write_text(yaml.safe_dump(fields, allow_unicode=True), encoding="utf-8")
    return path


def fake_card_fields(agent_id: str, capabilities: list[str], **fake: Any) -> dict[str, Any]:
    return {
        "id": agent_id,
        "name": f"Test {agent_id}",
        "room": "test",
        "runtime": "fake",
        "capabilities": capabilities,
        "fake": {"duration_seconds": 0, **fake},
    }


def wait_until(predicate: Callable[[], bool], timeout: float, interval: float = 0.05) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval)
    raise AssertionError(f"koşul {timeout}s içinde sağlanmadı")


class WorkerPool:
    """Runs Worker loops in threads (each with its own DB connections)."""

    def __init__(self, workers: list[Worker]) -> None:
        self.workers = workers
        self.threads = [threading.Thread(target=w.run, daemon=True) for w in workers]

    def __enter__(self) -> "WorkerPool":
        for t in self.threads:
            t.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for w in self.workers:
            w.stop_event.set()
        for t in self.threads:
            t.join(timeout=10)
