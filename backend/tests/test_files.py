"""Sprint 4: uploads, artifacts, Project File API, open questions."""

import uuid

from fastapi.testclient import TestClient

from app.board.service import Board
from app.files.service import StagedArtifact, artifact_target, safe_filename
from app.models import ProjectSection
from app.schemas.task import TaskSpec


def new_project(client: TestClient) -> str:
    return str(client.post("/api/projects", json={"name": "Dosya"}).json()["id"])


def test_upload_list_download(client: TestClient) -> None:
    pid = new_project(client)
    r = client.post(
        f"/api/projects/{pid}/uploads",
        files=[
            ("files", ("../../etc/parça listesi.xml", b"<a/>", "application/xml")),
            ("files", ("io.csv", b"x;y\n", "text/csv")),
        ],
    )
    assert r.status_code == 201, r.text
    first, second = r.json()
    assert first["filename"] == "parça listesi.xml" and first["size"] == 4
    listed = client.get(f"/api/projects/{pid}/uploads").json()
    assert {u["filename"] for u in listed} == {"parça listesi.xml", "io.csv"}
    body = client.get(f"/api/uploads/{second['id']}/download")
    assert body.status_code == 200 and body.content == b"x;y\n"
    events = client.get(f"/api/projects/{pid}/events").json()
    assert [e["type"] for e in events].count("upload.created") == 2
    # The prompt lists the uploaded files for the planner by default.
    assert client.post(f"/api/projects/{pid}/uploads", files=[]).status_code == 422


def test_safe_filename() -> None:
    assert safe_filename("../../x/../a b.xlsx") == "a_b.xlsx"
    assert safe_filename("..") == "dosya"


def test_artifact_registered_on_completion(client: TestClient, board: Board) -> None:
    pid = uuid.UUID(new_project(client))
    [task] = board.create_tasks(pid, [TaskSpec(title="Teklif", capability="pricing.quote")])
    board.claim(agent_id="a", capabilities=["pricing.quote"], worker_id="w", lease_seconds=30)
    relative, path = artifact_target(pid, "teklif.xlsx")
    path.write_bytes(b"PK")
    staged = StagedArtifact(kind="quote_excel", filename="teklif.xlsx", path=relative, size=2)
    board.complete(task.id, "w", result_summary="ok", artifacts=[staged])
    [artifact] = client.get(f"/api/projects/{pid}/artifacts").json()
    assert artifact["kind"] == "quote_excel" and artifact["task_id"] == str(task.id)
    assert client.get(f"/api/artifacts/{artifact['id']}/download").content == b"PK"
    created = [
        e
        for e in client.get(f"/api/projects/{pid}/events").json()
        if e["type"] == "artifact.created"
    ]
    assert created[0]["payload"]["name"] == "teklif.xlsx"


def test_project_file_and_open_question_answer(client: TestClient, board: Board) -> None:
    pid = uuid.UUID(new_project(client))
    [task] = board.create_tasks(
        pid,
        [
            TaskSpec(
                title="Oku",
                capability="project.read",
                output_sections=[ProjectSection.open_questions, ProjectSection.meta],
            )
        ],
    )
    board.claim(agent_id="a", capabilities=["project.read"], worker_id="w", lease_seconds=30)
    board.complete(
        task.id,
        "w",
        result_summary="ok",
        outputs={
            ProjectSection.meta: {"project_name": "Dolum"},
            ProjectSection.open_questions: {
                "items": [{"id": "q1", "question": "Pano IP sınıfı?", "asked_by": "a"}]
            },
        },
    )
    sections = client.get(f"/api/projects/{pid}/project-file").json()
    assert sorted(s["section"] for s in sections) == ["meta", "open_questions"]

    r = client.post(f"/api/projects/{pid}/open-questions/q1/answer", json={"answer": "IP54"})
    assert r.status_code == 200, r.text
    assert r.json()["revision"] == 2 and r.json()["written_by_agent"] == "kullanıcı"
    history = client.get(f"/api/projects/{pid}/project-file/open_questions").json()
    assert [h["revision"] for h in history] == [2, 1]
    assert history[0]["data"]["items"][0]["answer"] == "IP54"
    assert (
        client.post(
            f"/api/projects/{pid}/open-questions/yok/answer", json={"answer": "x"}
        ).status_code
        == 404
    )
