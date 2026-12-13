"""Sprint 1 acceptance tests (docs/GELISTIRME_PLANI.md, "Bitti sayılır")."""

import os
import signal
import subprocess
import sys
import uuid
from collections import Counter
from pathlib import Path

from app.agents.cards import AgentRegistry, load_registry
from app.agents.worker import Worker
from app.board.service import Board
from app.db import get_sessionmaker
from app.models import ProjectSection, TaskStatus
from app.project.service import latest_section
from app.schemas.task import TaskSpec
from tests.conftest import (
    BACKEND_DIR,
    FIXTURE_CARDS,
    WorkerPool,
    fake_card_fields,
    wait_until,
    write_card,
)


def _spec(key: str, capability: str, deps: list[str], sections: list[str]) -> TaskSpec:
    return TaskSpec.model_validate(
        {
            "key": key,
            "title": f"{key} ({capability})",
            "capability": capability,
            "depends_on": deps,
            "output_sections": sections,
        }
    )


# 10-task tree with two parallel branches joining at the end:
#   BOM branch: t1 -> t2 bom.extract -> t6 research.component -> t4 pricing.quote (also needs t2)
#   IO branch:  t1 -> t3 io.extract -> t10 research.component -> t5 plc.design (also needs t3)
#               -> t7 plc.generate -> t8 hmi.design
#   Join:       t9 plan.review needs t4 and t8
TREE = [
    _spec("t1", "project.read", [], ["meta"]),
    _spec("t2", "bom.extract", ["t1"], ["bom"]),
    _spec("t3", "io.extract", ["t1"], ["io_list"]),
    _spec("t6", "research.component", ["t2"], ["notes"]),
    _spec("t4", "pricing.quote", ["t2", "t6"], ["quote"]),
    _spec("t10", "research.component", ["t3"], []),
    _spec("t5", "plc.design", ["t3", "t10"], ["plc_ir"]),
    _spec("t7", "plc.generate", ["t5"], []),
    _spec("t8", "hmi.design", ["t7"], ["hmi_ir"]),
    _spec("t9", "plan.review", ["t4", "t8"], []),
]


def _all_finished(board: Board, project_id: uuid.UUID) -> bool:
    return all(
        t.status in (TaskStatus.done, TaskStatus.failed) for t in board.list_tasks(project_id)
    )


def test_three_fake_agents_finish_ten_task_tree_in_order_and_in_parallel(
    board: Board, registry: AgentRegistry
) -> None:
    project = board.create_project("Entegrasyon")
    tasks = board.create_tasks(project.id, TREE, known_capabilities=registry.capabilities())
    assert len(tasks) == 10

    workers = [Worker(card, board, poll_interval=0.05, lease_seconds=5) for card in registry.all()]
    assert len(workers) == 3
    with WorkerPool(workers):
        wait_until(lambda: _all_finished(board, project.id), timeout=30)

    final = {t.title.split(" ")[0]: t for t in board.list_tasks(project.id)}
    assert {t.status for t in final.values()} == {TaskStatus.done}

    # Order: every task started only after all its dependencies finished.
    by_id = {t.id: t for t in final.values()}
    for t in final.values():
        assert t.started_at is not None and t.finished_at is not None
        for dep in t.depends_on:
            dep_finished = by_id[dep].finished_at
            assert dep_finished is not None and dep_finished <= t.started_at, t.title

    # Right agent for each capability.
    for t in final.values():
        assert t.capability in registry.get(t.assigned_agent or "").capabilities

    # Parallel branches: the BOM branch and the IO branch overlapped in time.
    t2, t3 = final["t2"], final["t3"]
    assert t2.started_at and t3.started_at and t2.finished_at and t3.finished_at
    assert t2.started_at < t3.finished_at and t3.started_at < t2.finished_at
    assert t2.assigned_agent != t3.assigned_agent

    # Outputs landed in the Project File.
    with get_sessionmaker()() as s:
        bom = latest_section(s, project_id=project.id, section=ProjectSection.bom)
    assert (
        bom is not None and bom.data["items"] == [] and bom.data["provenance"]["agent"] == "ajan-b"
    )


def test_twenty_workers_never_claim_the_same_task(board: Board, tmp_path: Path) -> None:
    write_card(tmp_path, **fake_card_fields("yogun", ["bom.extract"], duration_seconds=0.01))
    card = load_registry(tmp_path).get("yogun")
    project = board.create_project("Eşzamanlılık")
    n_tasks = 200
    board.create_tasks(
        project.id,
        [
            TaskSpec(title=f"Görev {i}", capability="bom.extract", input={"i": i})
            for i in range(n_tasks)
        ],
    )

    workers = [
        Worker(card, board, worker_id=f"w{i:02d}", poll_interval=0.01, lease_seconds=30)
        for i in range(20)
    ]
    with WorkerPool(workers):
        wait_until(lambda: _all_finished(board, project.id), timeout=60)

    tasks = board.list_tasks(project.id)
    assert all(t.status is TaskStatus.done for t in tasks)
    assert all(t.attempts == 1 for t in tasks), "bir görev birden fazla kez üstlenildi"

    claims = Counter(
        e.task_id
        for e in board.list_events(project.id, limit=10_000)
        if e.type == "task.updated" and e.payload["status"] == "claimed"
    )
    assert len(claims) == n_tasks and set(claims.values()) == {1}
    # The work really was spread over many workers.
    assert len({t.worker_id for t in tasks}) >= 10


def test_killed_worker_task_moves_to_another_worker_after_lease(
    board: Board, tmp_path: Path
) -> None:
    cards = tmp_path / "cards"
    write_card(cards, **fake_card_fields("yavas", ["plc.generate"], duration_seconds=600))
    write_card(cards, **fake_card_fields("hizli", ["plc.generate"], result_summary="kurtarıldı"))
    project = board.create_project("Çökme")
    (task,) = board.create_tasks(project.id, [TaskSpec(title="Uzun iş", capability="plc.generate")])

    proc = subprocess.Popen(
        [
            sys.executable, "-m", "app.agents.worker",
            "--card", "yavas", "--cards-dir", str(cards),
            "--worker-id", "kurban", "--lease-seconds", "1.5", "--poll-interval", "0.1",
        ],
        cwd=BACKEND_DIR,
        env=os.environ.copy(),
    )  # fmt: skip
    try:
        wait_until(lambda: board.get_task(task.id).status is TaskStatus.running, timeout=20)
        assert board.get_task(task.id).worker_id == "kurban"
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()

    rescuer = Worker(
        load_registry(cards).get("hizli"),
        board,
        worker_id="kurtarici",
        poll_interval=0.1,
        lease_seconds=5,
    )
    # Before the lease runs out nobody else may take the task.
    assert rescuer.run_once() is False

    with WorkerPool([rescuer]):
        wait_until(lambda: board.get_task(task.id).status is TaskStatus.done, timeout=15)

    final = board.get_task(task.id)
    assert final.worker_id == "kurtarici" and final.assigned_agent == "hizli"
    assert final.attempts == 2 and final.result_summary == "kurtarıldı"
    reasons = [
        e.payload.get("reason") for e in board.list_events(project.id) if e.type == "task.updated"
    ]
    assert "lease_expired" in reasons


def test_new_fake_agent_joins_by_adding_only_a_yaml_card(board: Board, tmp_path: Path) -> None:
    cards = tmp_path / "cards"
    cards.mkdir()
    for path in FIXTURE_CARDS.glob("*.yaml"):
        (cards / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")

    before = load_registry(cards)
    assert "doc.write" not in before.capabilities()

    write_card(
        cards,
        **fake_card_fields(
            "dokumantasyon", ["doc.write"], result_summary="Fonksiyon tarifi yazıldı"
        ),
    )
    registry = load_registry(cards)
    assert "doc.write" in registry.capabilities()

    project = board.create_project("Yeni ajan")
    (task,) = board.create_tasks(
        project.id,
        [TaskSpec(title="Fonksiyon tarifi", capability="doc.write", output_sections=["notes"])],
        known_capabilities=registry.capabilities(),
    )
    workers = [Worker(c, board, poll_interval=0.05) for c in registry.all()]
    with WorkerPool(workers):
        wait_until(lambda: board.get_task(task.id).status is TaskStatus.done, timeout=10)

    done = board.get_task(task.id)
    assert done.assigned_agent == "dokumantasyon"
    assert done.result_summary == "Fonksiyon tarifi yazıldı"


def test_twenty_simultaneous_claims_on_few_tasks(board: Board) -> None:
    """All 20 claimers hit the board at the same instant; each task goes to exactly one."""
    import threading

    project = board.create_project("Aynı an")
    board.create_tasks(
        project.id, [TaskSpec(title=f"G{i}", capability="bom.extract") for i in range(5)]
    )
    barrier = threading.Barrier(20)
    results: list[uuid.UUID | None] = [None] * 20

    def claimer(i: int) -> None:
        barrier.wait()
        task = board.claim(
            agent_id="a", capabilities=["bom.extract"], worker_id=f"w{i}", lease_seconds=30
        )
        results[i] = task.id if task else None

    threads = [threading.Thread(target=claimer, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    won = [r for r in results if r is not None]
    assert len(won) == 5 and len(set(won)) == 5
