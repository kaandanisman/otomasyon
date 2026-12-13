"""REST API: projects, tasks, events, agents."""

import uuid

from fastapi.testclient import TestClient


def _project(client: TestClient) -> str:
    r = client.post("/api/projects", json={"name": "Dolum hattı", "customer": "ACME"})
    assert r.status_code == 201
    project_id: str = r.json()["id"]
    return project_id


def test_create_and_get_project(client: TestClient) -> None:
    project_id = _project(client)
    r = client.get(f"/api/projects/{project_id}")
    assert r.status_code == 200 and r.json()["customer"] == "ACME"
    assert [p["id"] for p in client.get("/api/projects").json()] == [project_id]


def test_unknown_project_is_404(client: TestClient) -> None:
    assert client.get(f"/api/projects/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/api/projects/{uuid.uuid4()}/tasks").status_code == 404


def test_create_tasks_list_and_detail(client: TestClient) -> None:
    project_id = _project(client)
    r = client.post(
        f"/api/projects/{project_id}/tasks",
        json=[
            {"key": "oku", "title": "Projeyi oku", "capability": "project.read"},
            {
                "key": "bom",
                "title": "BOM çıkar",
                "capability": "bom.extract",
                "depends_on": ["oku"],
                "output_sections": ["bom"],
            },
        ],
    )
    assert r.status_code == 201, r.text
    created = r.json()
    assert [t["status"] for t in created] == ["ready", "pending"]
    assert created[1]["depends_on"] == [created[0]["id"]]

    listed = client.get(f"/api/projects/{project_id}/tasks").json()
    assert [t["title"] for t in listed] == ["Projeyi oku", "BOM çıkar"]

    detail = client.get(f"/api/tasks/{created[1]['id']}").json()
    assert detail["output_sections"] == ["bom"] and detail["status"] == "pending"
    assert client.get(f"/api/tasks/{uuid.uuid4()}").status_code == 404


def test_task_with_unknown_capability_is_rejected(client: TestClient) -> None:
    project_id = _project(client)
    r = client.post(
        f"/api/projects/{project_id}/tasks",
        json=[{"title": "Uçuş planı", "capability": "flight.plan"}],
    )
    assert r.status_code == 422 and "flight.plan" in r.json()["detail"]


def test_cyclic_tasks_are_rejected(client: TestClient) -> None:
    project_id = _project(client)
    r = client.post(
        f"/api/projects/{project_id}/tasks",
        json=[
            {"key": "a", "title": "A", "capability": "project.read", "depends_on": ["b"]},
            {"key": "b", "title": "B", "capability": "project.read", "depends_on": ["a"]},
        ],
    )
    assert r.status_code == 422 and "döngü" in r.json()["detail"]


def test_events_are_written_and_paginated(client: TestClient) -> None:
    project_id = _project(client)
    client.post(
        f"/api/projects/{project_id}/tasks",
        json=[{"title": "Projeyi oku", "capability": "project.read"}],
    )
    events = client.get(f"/api/projects/{project_id}/events").json()
    assert [e["type"] for e in events] == ["project.created", "task.created"]
    after = client.get(f"/api/projects/{project_id}/events", params={"after_id": events[0]["id"]})
    assert [e["type"] for e in after.json()] == ["task.created"]


def test_agents_endpoint_lists_cards(client: TestClient) -> None:
    agents = client.get("/api/agents").json()
    assert [a["id"] for a in agents] == ["ajan-a", "ajan-b", "ajan-c"]
    assert agents[1]["capabilities"] == ["bom.extract", "pricing.quote"]
