"""Board service: task graph, claim, lease, retries, budget, approvals, events."""

import time
import uuid

import pytest
from sqlalchemy import select, text

from app.board.errors import InvalidTaskGraphError, NotFoundError, UnknownCapabilityError
from app.board.service import Board
from app.db import get_engine, get_sessionmaker
from app.models import (
    Approval,
    ApprovalDecision,
    ProjectFileRevision,
    ProjectSection,
    Task,
    TaskStatus,
)
from app.schemas.task import TaskSpec

CAPS = ["project.read", "bom.extract", "pricing.quote"]


def spec(key: str, capability: str = "project.read", **kw: object) -> TaskSpec:
    return TaskSpec.model_validate(
        {"key": key, "title": f"Görev {key}", "capability": capability, **kw}
    )


def claim(
    board: Board, worker: str = "w1", lease: float = 30, caps: list[str] = CAPS
) -> Task | None:
    return board.claim(agent_id="ajan", capabilities=caps, worker_id=worker, lease_seconds=lease)


def event_types(board: Board, project_id: uuid.UUID) -> list[str]:
    return [e.type for e in board.list_events(project_id)]


@pytest.fixture
def project_id(board: Board) -> uuid.UUID:
    return board.create_project("Test projesi", "Müşteri A").id


# ------------------------------------------------------------------ creation / graph


def test_tasks_without_open_dependencies_start_ready(board: Board, project_id: uuid.UUID) -> None:
    a, b = board.create_tasks(project_id, [spec("a"), spec("b", depends_on=["a"])])
    assert a.status is TaskStatus.ready
    assert b.status is TaskStatus.pending
    assert b.depends_on == [a.id]


def test_dependency_on_existing_done_task_is_ready(board: Board, project_id: uuid.UUID) -> None:
    (a,) = board.create_tasks(project_id, [spec("a")])
    t = claim(board)
    assert t is not None
    board.start(t.id, "w1")
    board.complete(t.id, "w1", result_summary="ok")
    (b,) = board.create_tasks(project_id, [spec("b", depends_on=[str(a.id)])])
    assert b.status is TaskStatus.ready


@pytest.mark.parametrize(
    "specs, message",
    [
        ([spec("a", depends_on=["b"]), spec("b", depends_on=["a"])], "döngü"),
        ([spec("a", depends_on=["a"])], "kendisine"),
        ([spec("a", depends_on=["yok"])], "bilinmeyen"),
        ([spec("a", depends_on=[str(uuid.uuid4())])], "olmayan bağımlılık"),
        ([spec("a"), spec("a")], "Yinelenen"),
    ],
)
def test_invalid_graphs_are_rejected(
    board: Board, project_id: uuid.UUID, specs: list[TaskSpec], message: str
) -> None:
    with pytest.raises(InvalidTaskGraphError, match=message):
        board.create_tasks(project_id, specs)
    assert board.list_tasks(project_id) == []  # nothing half-created


def test_unknown_capability_is_rejected(board: Board, project_id: uuid.UUID) -> None:
    with pytest.raises(UnknownCapabilityError, match=r"plc\.generate"):
        board.create_tasks(
            project_id, [spec("a", "plc.generate")], known_capabilities={"project.read"}
        )


def test_unknown_project(board: Board) -> None:
    with pytest.raises(NotFoundError):
        board.create_tasks(uuid.uuid4(), [spec("a")])


# ---------------------------------------------------------------------------- claim


def test_claim_respects_capability_and_priority(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(
        project_id,
        [
            spec("low", "bom.extract", priority=0),
            spec("high", "bom.extract", priority=5),
            spec("other", "pricing.quote", priority=9),
        ],
    )
    t = claim(board, caps=["bom.extract"])
    assert t is not None and t.title == "Görev high"
    assert t.status is TaskStatus.claimed
    assert t.attempts == 1 and t.worker_id == "w1" and t.lease_expires_at is not None
    assert claim(board, caps=["plc.design"]) is None


def test_claimed_task_is_not_claimed_again(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a")])
    assert claim(board, "w1") is not None
    assert claim(board, "w2") is None


# --------------------------------------------------------------- completion / release


def test_dependent_becomes_ready_only_when_all_dependencies_done(
    board: Board, project_id: uuid.UUID
) -> None:
    board.create_tasks(project_id, [spec("a"), spec("b"), spec("c", depends_on=["a", "b"])])
    first = claim(board, "w1")
    second = claim(board, "w2")
    assert first is not None and second is not None
    for t, w in ((first, "w1"), (second, "w2")):
        board.start(t.id, w)

    board.complete(first.id, "w1", result_summary="ok")
    c = next(t for t in board.list_tasks(project_id) if t.title == "Görev c")
    assert c.status is TaskStatus.pending

    board.complete(second.id, "w2", result_summary="ok")
    c = board.get_task(c.id)
    assert c.status is TaskStatus.ready


def test_complete_writes_project_file_revisions(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(
        project_id,
        [spec("a", output_sections=["meta"]), spec("b", output_sections=["meta"])],
    )
    for n in (1, 2):
        t = claim(board)
        assert t is not None
        board.start(t.id, "w1")
        board.complete(
            t.id, "w1", result_summary="ok", outputs={ProjectSection.meta: {"notes": f"n{n}"}}
        )
    with get_sessionmaker()() as s:
        revs = s.scalars(select(ProjectFileRevision).order_by(ProjectFileRevision.revision)).all()
    assert [(r.section, r.revision, r.data) for r in revs] == [
        (ProjectSection.meta, 1, {"notes": "n1", "standards": []}),
        (ProjectSection.meta, 2, {"notes": "n2", "standards": []}),
    ]
    assert all(r.written_by_agent == "ajan" for r in revs)


def test_writing_undeclared_section_fails_task(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a", output_sections=["meta"])])
    t = claim(board)
    assert t is not None
    status = board.complete(t.id, "w1", result_summary="x", outputs={ProjectSection.bom: {}})
    assert status is TaskStatus.failed
    assert "bom" in (board.get_task(t.id).error or "")


def test_stale_worker_cannot_complete(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a")])
    t = claim(board, "w1")
    assert t is not None
    assert board.complete(t.id, "someone-else", result_summary="x") is None
    assert board.heartbeat(t.id, "someone-else", 30) is False
    assert board.get_task(t.id).status is TaskStatus.claimed


# ------------------------------------------------------------------ lease / retries


def _expire_leases() -> None:
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE tasks SET lease_expires_at = now() - interval '1 second'"))


def test_expired_lease_returns_task_to_ready(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a")])
    t = claim(board, "w1")
    assert t is not None
    board.start(t.id, "w1")
    assert board.reclaim_expired() == []  # lease still valid

    _expire_leases()
    assert board.reclaim_expired() == [t.id]
    task = board.get_task(t.id)
    assert task.status is TaskStatus.ready and task.worker_id is None
    assert board.heartbeat(t.id, "w1", 30) is False  # old worker learns it lost the lease

    again = claim(board, "w2")
    assert again is not None and again.id == t.id and again.attempts == 2


def test_heartbeat_extends_lease(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a")])
    t = claim(board, "w1", lease=0.5)
    assert t is not None
    for _ in range(3):
        time.sleep(0.3)
        assert board.heartbeat(t.id, "w1", 0.5)
        assert board.reclaim_expired() == []
    time.sleep(0.7)
    assert board.reclaim_expired() == [t.id]


def test_lease_expiry_respects_max_attempts(board: Board, project_id: uuid.UUID) -> None:
    (created,) = board.create_tasks(project_id, [spec("a", max_attempts=2)])
    for attempt in (1, 2):
        t = claim(board, f"w{attempt}")
        assert t is not None and t.attempts == attempt
        _expire_leases()
        board.reclaim_expired()
    task = board.get_task(created.id)
    assert task.status is TaskStatus.failed
    assert "deneme hakkı bitti" in (task.error or "")
    assert claim(board) is None


def test_fail_retries_until_max_attempts(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a", max_attempts=2)])
    t = claim(board)
    assert t is not None
    assert board.fail(t.id, "w1", error="geçici") is TaskStatus.ready
    t = claim(board)
    assert t is not None
    assert board.fail(t.id, "w1", error="yine") is TaskStatus.failed
    assert board.get_task(t.id).error == "yine"


def test_non_retryable_failure_is_final(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a")])
    t = claim(board)
    assert t is not None
    assert board.fail(t.id, "w1", error="kalıcı", retryable=False) is TaskStatus.failed


def test_budget_exceeded_fails_task(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a", budget_tokens=100), spec("b", depends_on=["a"])])
    t = claim(board)
    assert t is not None
    status = board.complete(t.id, "w1", result_summary="ok", used_tokens=101)
    assert status is TaskStatus.failed
    task = board.get_task(t.id)
    assert task.used_tokens == 101 and "bütçe" in (task.error or "")
    b = next(x for x in board.list_tasks(project_id) if x.title == "Görev b")
    assert b.status is TaskStatus.pending  # never released


def test_budget_exceeded_on_failure_is_not_retried(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(project_id, [spec("a", budget_tokens=10)])
    t = claim(board)
    assert t is not None
    assert board.fail(t.id, "w1", error="hata", used_tokens=50) is TaskStatus.failed


# ------------------------------------------------------------------------ approvals


@pytest.mark.parametrize("decision", [ApprovalDecision.approved, ApprovalDecision.rejected])
def test_approval_gate(board: Board, project_id: uuid.UUID, decision: ApprovalDecision) -> None:
    board.create_tasks(project_id, [spec("a", requires_approval=True), spec("b", depends_on=["a"])])
    t = claim(board)
    assert t is not None
    assert board.complete(t.id, "w1", result_summary="ok") is TaskStatus.waiting_approval
    b = next(x for x in board.list_tasks(project_id) if x.title == "Görev b")
    assert b.status is TaskStatus.pending

    with get_sessionmaker()() as s:
        approval = s.scalars(select(Approval)).one()
    board.resolve_approval(approval.id, decision, decided_by="mühendis", comment="kontrol")

    expected = TaskStatus.done if decision is ApprovalDecision.approved else TaskStatus.failed
    assert board.get_task(t.id).status is expected
    expected_b = TaskStatus.ready if decision is ApprovalDecision.approved else TaskStatus.pending
    assert board.get_task(b.id).status is expected_b
    with pytest.raises(InvalidTaskGraphError):
        board.resolve_approval(approval.id, decision, decided_by="x")


# --------------------------------------------------------------------------- events


def test_every_transition_is_recorded(board: Board, project_id: uuid.UUID) -> None:
    board.create_tasks(
        project_id, [spec("a", output_sections=["meta"]), spec("b", depends_on=["a"])]
    )
    t = claim(board)
    assert t is not None
    board.start(t.id, "w1")
    board.complete(t.id, "w1", result_summary="ok", outputs={ProjectSection.meta: {}})

    assert event_types(board, project_id) == [
        "project.created",
        "task.created",
        "task.created",
        "task.updated",  # a: ready -> claimed
        "task.updated",  # a: claimed -> running
        "project_file.updated",
        "task.updated",  # a: running -> done
        "task.updated",  # b: pending -> ready
    ]
    updates = [e.payload for e in board.list_events(project_id) if e.type == "task.updated"]
    assert [(u["from_status"], u["status"]) for u in updates] == [
        ("ready", "claimed"),
        ("claimed", "running"),
        ("running", "done"),
        ("pending", "ready"),
    ]
    assert board.list_events(project_id, after_id=7)[0].type == "task.updated"
