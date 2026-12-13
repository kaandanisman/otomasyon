"""Sprint 2: events reach WebSocket clients (replay from Postgres + live via Redis)."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.agents.cards import load_registry
from app.agents.worker import Worker
from app.board.service import Board
from app.db import get_sessionmaker
from app.events.publisher import set_publisher
from app.events.recorder import record_event
from app.models import TaskStatus
from app.schemas.task import TaskSpec
from tests.conftest import fake_card_fields, write_card


class RecordingPublisher:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def publish(self, message: dict[str, Any]) -> None:
        self.messages.append(message)


@pytest.fixture
def published() -> Iterator[list[dict[str, Any]]]:
    recorder = RecordingPublisher()
    previous = set_publisher(recorder)
    yield recorder.messages
    set_publisher(previous)


def test_events_are_published_after_commit(board: Board, published: list[dict[str, Any]]) -> None:
    project = board.create_project("Yayın")
    board.create_tasks(project.id, [TaskSpec(title="Oku", capability="project.read")])
    assert [m["type"] for m in published] == ["project.created", "task.created"]
    message = published[1]
    assert message["project_id"] == str(project.id)
    assert message["data"]["title"] == "Oku" and message["data"]["status"] == "ready"
    assert isinstance(message["id"], int) and message["ts"]


def test_rolled_back_events_are_never_published(
    board: Board, published: list[dict[str, Any]]
) -> None:
    project = board.create_project("Geri alma")
    published.clear()
    with pytest.raises(RuntimeError), get_sessionmaker().begin() as s:
        record_event(s, project_id=project.id, type="task.updated", payload={})
        s.flush()
        raise RuntimeError("iş hatası")
    assert published == []
    assert [e.type for e in board.list_events(project.id)] == ["project.created"]


def test_websocket_replays_history_then_streams_live(client: TestClient, board: Board) -> None:
    project = board.create_project("Canlı")
    board.create_tasks(project.id, [TaskSpec(title="Oku", capability="project.read")])

    with client.websocket_connect(f"/ws/projects/{project.id}?after_id=0") as ws:
        replay = [ws.receive_json() for _ in range(3)]
        assert [m["type"] for m in replay] == ["project.created", "task.created", "replay.done"]

        board.create_tasks(project.id, [TaskSpec(title="BOM", capability="bom.extract")])
        live = ws.receive_json()
        assert live["type"] == "task.created" and live["data"]["title"] == "BOM"
        assert live["id"] > replay[1]["id"]


def test_websocket_after_id_skips_known_events(client: TestClient, board: Board) -> None:
    project = board.create_project("Devam")
    tasks = board.create_tasks(project.id, [TaskSpec(title="Oku", capability="project.read")])
    last = board.list_events(project.id)[-1].id
    board.create_tasks(
        project.id, [TaskSpec(title="BOM", capability="bom.extract", depends_on=[str(tasks[0].id)])]
    )
    with client.websocket_connect(f"/ws/projects/{project.id}?after_id={last}") as ws:
        first = ws.receive_json()
        assert first["type"] == "task.created" and first["data"]["title"] == "BOM"
        assert ws.receive_json()["type"] == "replay.done"


def test_websocket_unknown_project_is_closed(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(f"/ws/projects/{uuid.uuid4()}") as ws,
    ):
        ws.receive_json()
    assert exc.value.code == 4404


def test_prompt_needs_a_planner(client: TestClient) -> None:
    project_id = client.post("/api/projects", json={"name": "Prompt"}).json()["id"]
    r = client.post(
        f"/api/projects/{project_id}/prompt",
        json={"text": "Ekteki EPLAN projesi için teklif ve PLC yazılımı hazırla"},
    )
    # Fixture cards lack plan.decompose: an unknown capability must be refused, not queued.
    assert r.status_code == 422 and "plan.decompose" in r.json()["detail"]


def test_prompt_with_roster_cards(board: Board) -> None:
    from app.config import get_settings
    from app.main import create_app

    with TestClient(create_app(cards_dir=get_settings().cards_dir)) as c:
        project_id = c.post("/api/projects", json={"name": "Prompt"}).json()["id"]
        r = c.post(f"/api/projects/{project_id}/prompt", json={"text": "Teklif hazırla"})
    assert r.status_code == 201, r.text
    [task] = r.json()
    # One planning task; the Proje Müdürü turns it into the task tree (Sprint 3).
    assert task["capability"] == "plan.decompose" and task["status"] == "ready"
    assert task["input"]["prompt"] == "Teklif hazırla" and task["input"]["expects_plan"]


def test_fake_agent_speaks_and_reports_status(board: Board, tmp_path: Any) -> None:
    write_card(
        tmp_path,
        **fake_card_fields(
            "konuskan", ["doc.write"], duration_seconds=0.2, speech=["{title} başladı", "Bitiyor"]
        ),
    )
    worker = Worker(load_registry(tmp_path).get("konuskan"), board, poll_interval=0.05)
    project = board.create_project("Konuşma")
    (task,) = board.create_tasks(project.id, [TaskSpec(title="Tarif", capability="doc.write")])
    assert worker.run_once()
    assert board.get_task(task.id).status is TaskStatus.done

    agent_events = board.list_events(project.id, agent_id="konuskan")
    speech = [e.payload["text"] for e in agent_events if e.type == "agent.speech"]
    assert speech == ["Tarif başladı", "Bitiyor"]
    statuses = [e.payload["status"] for e in agent_events if e.type == "agent.status"]
    assert statuses == ["working", "idle"]
    last_two = board.list_events(project.id, limit=2, latest=True)
    assert [e.type for e in last_two] == ["task.updated", "agent.status"]
