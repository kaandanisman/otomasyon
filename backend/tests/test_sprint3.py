"""Sprint 3: `claude` runtime with a scripted LLM, Project File tools, costs, the planner."""

import json
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.agents.cards import AgentRegistry, load_registry
from app.agents.executors import RuntimeOptions
from app.agents.worker import Worker
from app.board.plan import PlanLimits
from app.board.service import Board
from app.config import get_settings
from app.db import get_sessionmaker
from app.llm import LLMError, LLMRequest, LLMResponse, ScriptedLLMClient
from app.llm.fake import final_text, refusal, tool_call
from app.models import ProjectSection, Task, TaskStatus
from app.schemas.task import TaskSpec
from tests.conftest import fake_card_fields, write_card

PLANNER_PROMPT = "Sen test planlayıcısısın."


# ---------------------------------------------------------------------- fixtures


def make_office(tmp_path: Path, **planner: Any) -> AgentRegistry:
    """A planner (claude runtime) plus two fake specialists."""
    cards = tmp_path / "cards"
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "planlayici.md").write_text(PLANNER_PROMPT, encoding="utf-8")
    write_card(
        cards,
        **{
            "id": "planlayici",
            "name": "Planlayıcı",
            "room": "yonetim",
            "runtime": "claude",
            "system_prompt": "prompts/planlayici.md",
            "capabilities": ["plan.decompose"],
            "reads": ["meta", "bom"],
            "writes": ["open_questions", "bom"],
            "tools": [
                "project_file.read",
                "project_file.write",
                "say",
                "task_board.propose_plan",
            ],
            **planner,
        },
    )
    write_card(cards, **fake_card_fields("okuyucu", ["project.read", "bom.extract"]))
    write_card(
        cards,
        **{
            **fake_card_fields("fiyatci", ["pricing.quote"]),
            "approval_required_for": ["pricing.quote"],
        },
    )
    return load_registry(cards)


def planner_worker(
    registry: AgentRegistry, board: Board, client: ScriptedLLMClient, tmp_path: Path
) -> Worker:
    return Worker(
        registry.get("planlayici"),
        board,
        poll_interval=0.05,
        registry=registry,
        options=RuntimeOptions(prompts_root=tmp_path, llm_client=client),
    )


def plan_task(board: Board, project_id: uuid.UUID, **spec: Any) -> Task:
    fields: dict[str, Any] = {
        "title": "Talebi incele ve işi planla",
        "capability": "plan.decompose",
        "input": {"prompt": "Ekteki proje için teklif hazırla", "expects_plan": True},
        **spec,
    }
    [task] = board.create_tasks(project_id, [TaskSpec.model_validate(fields)])
    return task


def plan_item(key: str, capability: str, deps: list[str] | None = None) -> dict[str, Any]:
    return {
        "key": key,
        "title": f"{key} görevi",
        "capability": capability,
        "instructions": f"{key} yap",
        "output_sections": [],
        "depends_on": deps or [],
        "requires_approval": False,
        "priority": 0,
    }


GOOD_PLAN = {
    "summary": "Oku, BOM çıkar, fiyatlandır.",
    "tasks": [
        plan_item("oku", "project.read"),
        plan_item("bom", "bom.extract", ["oku"]),
        plan_item("fiyat", "pricing.quote", ["bom"]),
    ],
}


def tool_results(request: LLMRequest) -> list[dict[str, Any]]:
    last = request.messages[-1]
    assert last["role"] == "user"
    content = last["content"]
    assert isinstance(content, list)
    return content


def events_of(board: Board, project_id: uuid.UUID, type_: str) -> list[dict[str, Any]]:
    return [e.payload for e in board.list_events(project_id) if e.type == type_]


@pytest.fixture
def project_id(board: Board) -> uuid.UUID:
    return board.create_project("Sprint 3").id


# ----------------------------------------------------------------- the planner


def test_invalid_capability_plan_is_rejected_and_requested_again(
    board: Board, project_id: uuid.UUID, tmp_path: Path
) -> None:
    registry = make_office(tmp_path)
    bad_plan = {"summary": "x", "tasks": [plan_item("uydurma", "magic.wand")]}
    seen_error: list[str] = []

    def after_rejection(request: LLMRequest) -> LLMResponse:
        [result] = tool_results(request)
        assert result["is_error"] is True
        seen_error.append(result["content"])
        return tool_call("task_board__propose_plan", GOOD_PLAN)

    def after_accept(request: LLMRequest) -> LLMResponse:
        [result] = tool_results(request)
        assert "is_error" not in result and "kabul" in result["content"]
        return final_text("Talebi 3 göreve böldüm.")

    client = ScriptedLLMClient(
        [
            tool_call("say", {"text": "Talebi okuyorum"}),
            tool_call("task_board__propose_plan", bad_plan),
            after_rejection,
            after_accept,
        ]
    )
    task = plan_task(board, project_id)
    assert planner_worker(registry, board, client, tmp_path).run_once()

    # The rejection named the bad capability and listed the valid ones.
    assert "magic.wand" in seen_error[0]
    assert all(c in seen_error[0] for c in ("project.read", "bom.extract", "pricing.quote"))

    done = board.get_task(task.id)
    assert done.status is TaskStatus.done
    assert done.result_summary == "Talebi 3 göreve böldüm."
    children = [t for t in board.list_tasks(project_id) if t.parent_id == task.id]
    by_title = {t.title: t for t in children}
    assert sorted(by_title) == ["bom görevi", "fiyat görevi", "oku görevi"]
    assert by_title["oku görevi"].status is TaskStatus.ready
    assert by_title["bom görevi"].depends_on == [by_title["oku görevi"].id]
    assert by_title["bom görevi"].status is TaskStatus.pending
    # The pricing card marks its capability approval-bound (CLAUDE.md rule 2).
    assert by_title["fiyat görevi"].requires_approval is True
    assert by_title["oku görevi"].input == {"instructions": "oku yap"}

    # The model saw the card's system prompt and only the card's tools.
    first = client.requests[0]
    assert first.system == PLANNER_PROMPT
    assert sorted(t["name"] for t in first.tools) == [
        "project_file__read",
        "say",
        "task_board__propose_plan",
    ]  # no write tool: the task declares no output section
    plan_tool = next(t for t in first.tools if t["name"] == "task_board__propose_plan")
    enum = plan_tool["input_schema"]["properties"]["tasks"]["items"]["properties"]["capability"]
    assert enum["enum"] == sorted(registry.capabilities())

    # Speech, activity and one audited LLM call per request, with cost.
    speech = events_of(board, project_id, "agent.speech")
    assert [s["text"] for s in speech] == ["Talebi okuyorum"]
    activities = [e["activity"] for e in events_of(board, project_id, "agent.status")]
    assert any(a and a.startswith("Görev planı hazırlanıyor") for a in activities)
    calls = events_of(board, project_id, "llm.call")
    assert len(calls) == 4
    assert all(c["model"] == "claude-opus-5-5" and c["cost_usd"] > 0 for c in calls)
    assert calls[1]["tools"] == ["task_board__propose_plan"]
    total = sum(c["cost_usd"] for c in calls)
    assert float(done.cost_usd) == pytest.approx(total, abs=1e-6)
    assert done.used_tokens == sum(c["total_tokens"] for c in calls)
    # The finished task event carries the cost for the UI.
    finished = [e for e in events_of(board, project_id, "task.updated") if e["id"] == str(task.id)]
    assert finished[-1]["status"] == "done" and finished[-1]["cost_usd"] > 0


def test_planner_is_reminded_when_it_stops_without_a_plan(
    board: Board, project_id: uuid.UUID, tmp_path: Path
) -> None:
    registry = make_office(tmp_path)

    def reminded(request: LLMRequest) -> LLMResponse:
        last = request.messages[-1]
        assert "propose_plan" in last["content"]
        return tool_call("task_board__propose_plan", GOOD_PLAN)

    client = ScriptedLLMClient(
        [final_text("Bence plan şöyle olmalı..."), reminded, final_text("Plan hazır.")]
    )
    task = plan_task(board, project_id)
    planner_worker(registry, board, client, tmp_path).run_once()
    assert board.get_task(task.id).status is TaskStatus.done
    assert len([t for t in board.list_tasks(project_id) if t.parent_id == task.id]) == 3


def test_plan_limits_are_enforced(board: Board, project_id: uuid.UUID, tmp_path: Path) -> None:
    registry = make_office(tmp_path)
    board.plan_limits = PlanLimits(max_tasks_per_plan=2)
    client = ScriptedLLMClient(
        [
            tool_call("task_board__propose_plan", GOOD_PLAN),
            lambda r: (
                tool_call(
                    "task_board__propose_plan",
                    {"summary": "küçük", "tasks": GOOD_PLAN["tasks"][:2]},
                )
                if "en fazla 2" in tool_results(r)[0]["content"]
                else final_text("beklenmedik")
            ),
            final_text("İki görevlik plan."),
        ]
    )
    task = plan_task(board, project_id)
    planner_worker(registry, board, client, tmp_path).run_once()
    assert board.get_task(task.id).status is TaskStatus.done
    assert len(board.list_tasks(project_id)) == 3


def test_board_rejects_plans_that_break_limits(board: Board, project_id: uuid.UUID) -> None:
    """The board re-checks every plan (depth, size, capabilities) when the task completes."""
    board.plan_limits = PlanLimits(max_task_depth=2)
    root = plan_task(board, project_id)
    claimed = board.claim(
        agent_id="x", capabilities=["plan.decompose"], worker_id="w", lease_seconds=30
    )
    assert claimed is not None and claimed.id == root.id
    child_plan = [TaskSpec(key="alt", title="alt plan", capability="plan.decompose")]
    assert board.complete(root.id, "w", result_summary="ok", new_tasks=child_plan) is (
        TaskStatus.done
    )
    [child] = [t for t in board.list_tasks(project_id) if t.parent_id == root.id]

    assert board.claim(
        agent_id="x", capabilities=["plan.decompose"], worker_id="w", lease_seconds=30
    )
    grandchild = [TaskSpec(key="torun", title="çok derin", capability="plan.decompose")]
    status = board.complete(child.id, "w", result_summary="ok", new_tasks=grandchild)
    failed = board.get_task(child.id)
    assert status is TaskStatus.failed and "çok derin" in (failed.error or "")
    assert len(board.list_tasks(project_id)) == 2  # nothing of the failed plan was added

    board.plan_limits = PlanLimits()
    other = plan_task(board, project_id)
    board.claim(agent_id="x", capabilities=["plan.decompose"], worker_id="w", lease_seconds=30)
    status = board.complete(
        other.id,
        "w",
        result_summary="ok",
        new_tasks=[TaskSpec(key="a", title="a", capability="magic.wand")],
        known_capabilities={"plan.decompose"},
    )
    assert status is TaskStatus.failed
    assert "magic.wand" in (board.get_task(other.id).error or "")


# ------------------------------------------------------------- budget & errors


def test_budget_exceeded_fails_the_task(
    board: Board, project_id: uuid.UUID, tmp_path: Path
) -> None:
    registry = make_office(tmp_path)
    client = ScriptedLLMClient(
        [
            tool_call("say", {"text": "Başlıyorum"}, input_tokens=4000, output_tokens=500),
            tool_call("say", {"text": "Devam"}, input_tokens=6000, output_tokens=500),
        ]
    )
    task = plan_task(board, project_id, budget_tokens=10_000, max_attempts=3)
    planner_worker(registry, board, client, tmp_path).run_once()

    failed = board.get_task(task.id)
    assert failed.status is TaskStatus.failed  # not retried, although attempts remain
    assert failed.attempts == 1
    assert "bütçesi aşıldı" in (failed.error or "")
    assert failed.used_tokens == 11_000
    assert failed.cost_usd > Decimal(0)
    assert client.remaining == 0


def test_card_token_limit_also_applies(board: Board, project_id: uuid.UUID, tmp_path: Path) -> None:
    registry = make_office(tmp_path, limits={"max_tokens_per_task": 1500})
    client = ScriptedLLMClient([tool_call("say", {"text": "x"}, input_tokens=2000)])
    task = plan_task(board, project_id)
    planner_worker(registry, board, client, tmp_path).run_once()
    assert board.get_task(task.id).status is TaskStatus.failed


def test_tool_call_limit(board: Board, project_id: uuid.UUID, tmp_path: Path) -> None:
    registry = make_office(tmp_path, limits={"max_tool_calls": 2})
    client = ScriptedLLMClient([tool_call("say", {"text": str(i)}) for i in range(3)])
    task = plan_task(board, project_id)
    planner_worker(registry, board, client, tmp_path).run_once()
    failed = board.get_task(task.id)
    assert failed.status is TaskStatus.failed and "Araç çağrısı sınırı" in (failed.error or "")


def test_refusal_fails_without_retry(board: Board, project_id: uuid.UUID, tmp_path: Path) -> None:
    registry = make_office(tmp_path)
    task = plan_task(board, project_id)
    planner_worker(registry, board, ScriptedLLMClient([refusal()]), tmp_path).run_once()
    failed = board.get_task(task.id)
    assert failed.status is TaskStatus.failed and "refusal" in (failed.error or "")


def test_transient_llm_error_is_retried(
    board: Board, project_id: uuid.UUID, tmp_path: Path
) -> None:
    registry = make_office(tmp_path)
    client = ScriptedLLMClient(
        [
            LLMError("aşırı yük", retryable=True),
            tool_call("task_board__propose_plan", GOOD_PLAN),
            final_text("Tamam"),
        ]
    )
    task = plan_task(board, project_id)
    worker = planner_worker(registry, board, client, tmp_path)
    worker.run_once()
    assert board.get_task(task.id).status is TaskStatus.ready  # back in the queue
    worker.run_once()
    assert board.get_task(task.id).status is TaskStatus.done


# ------------------------------------------------------------- Project File tools


def test_section_permissions(board: Board, project_id: uuid.UUID, tmp_path: Path) -> None:
    registry = make_office(tmp_path)

    def check(request: LLMRequest) -> LLMResponse:
        results = tool_results(request)
        assert results[0]["is_error"] and "erişim yok" in results[0]["content"]
        assert results[1]["is_error"] and "aracı yok" in results[1]["content"]
        return final_text("ok")

    client = ScriptedLLMClient(
        [
            LLMResponse(
                model="claude-opus-5-5",
                stop_reason="tool_use",
                content=[
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "project_file__read",
                        "input": {"section": "plc_ir"},
                    },
                    {
                        "type": "tool_use",
                        "id": "t2",
                        "name": "project_file__write",
                        "input": {"section": "meta", "data": {}},
                    },
                ],
                usage=tool_call("say", {}).usage,
            ),
            check,
        ]
    )
    task = plan_task(board, project_id, input={"prompt": "x"})
    planner_worker(registry, board, client, tmp_path).run_once()
    assert board.get_task(task.id).status is TaskStatus.done
    # No plan was asked for: the planning tool is not offered at all.
    assert "task_board__propose_plan" not in [t["name"] for t in client.requests[0].tools]


def test_write_is_validated_and_committed_on_completion(
    board: Board, project_id: uuid.UUID, tmp_path: Path
) -> None:
    registry = make_office(tmp_path)
    unsourced = {
        "items": [{"item_no": 1, "description": "Kontaktör", "qty": 2, "unit_price": 40.0}]
    }
    sourced = {
        "items": [
            {
                "item_no": 1,
                "description": "Kontaktör",
                "qty": 2,
                "unit_price": 40.0,
                "currency": "EUR",
                "price_source": "fiyat_listesi_2026.xlsx",
                "price_date": "2026-11-01",
                "price_status": "verified",
            }
        ]
    }

    def fix(request: LLMRequest) -> LLMResponse:
        [result] = tool_results(request)
        assert result["is_error"] and "price_source" in result["content"]
        # Nothing is stored before the task completes.
        assert board.read_section(project_id, ProjectSection.bom) is None
        return tool_call("project_file__write", {"section": "bom", "data": sourced})

    def read_back(request: LLMRequest) -> LLMResponse:
        return tool_call("project_file__read", {"section": "bom"})

    def done(request: LLMRequest) -> LLMResponse:
        [result] = tool_results(request)
        assert "henüz kaydedilmemiş" in result["content"]
        return final_text("BOM yazıldı.")

    client = ScriptedLLMClient(
        [
            tool_call("project_file__write", {"section": "bom", "data": unsourced}),
            fix,
            read_back,
            done,
        ]
    )
    task = plan_task(board, project_id, input={"prompt": "BOM"}, output_sections=["bom"])
    planner_worker(registry, board, client, tmp_path).run_once()
    assert board.get_task(task.id).status is TaskStatus.done
    stored = board.read_section(project_id, ProjectSection.bom)
    assert stored is not None and stored[0] == 1
    assert stored[1]["items"][0]["price_source"] == "fiyat_listesi_2026.xlsx"


def test_board_rejects_invalid_section_data(board: Board, project_id: uuid.UUID) -> None:
    [task] = board.create_tasks(
        project_id,
        [TaskSpec(title="BOM", capability="bom.extract", output_sections=[ProjectSection.bom])],
    )
    board.claim(agent_id="x", capabilities=["bom.extract"], worker_id="w", lease_seconds=30)
    status = board.complete(
        task.id,
        "w",
        result_summary="ok",
        outputs={ProjectSection.bom: {"items": [{"item_no": 1, "qty": 1}]}},
    )
    assert status is TaskStatus.failed
    assert "description" in (board.get_task(task.id).error or "")
    assert board.read_section(project_id, ProjectSection.bom) is None


# -------------------------------------------------------- roster in fake LLM mode


def test_roster_planner_in_fake_mode_builds_the_task_tree(
    board: Board, project_id: uuid.UUID
) -> None:
    """LLM_MODE=fake: the real proje-muduru card runs its `fake` block (no API key)."""
    settings = get_settings()
    registry = load_registry(settings.cards_dir)
    card = registry.get("proje-muduru")
    assert card.runtime == "claude"
    worker = Worker(
        card,
        board,
        poll_interval=0.05,
        registry=registry,
        options=RuntimeOptions(prompts_root=settings.cards_dir.parent, llm_mode="fake"),
    )
    task = plan_task(board, project_id)
    board.plan_limits = PlanLimits()
    # Speed up: the fake block waits a couple of seconds by design.
    assert worker.run_once()
    children = [t for t in board.list_tasks(project_id) if t.parent_id == task.id]
    assert len(children) == 9
    # The same agent's review task does not plan again.
    review = plan_task(board, project_id, capability="plan.review", input={})
    board.plan_limits = PlanLimits()
    assert worker.run_once()
    assert board.get_task(review.id).status is TaskStatus.done
    assert len(board.list_tasks(project_id)) == 11
    assert {t.capability for t in children} <= registry.capabilities()
    assert [t.title for t in children if t.status is TaskStatus.ready] == ["Proje dosyalarını oku"]
    # Fake mode still reports usage, so the cost display works without an API key.
    call = events_of(board, project_id, "llm.call")[0]
    assert call["simulated"] is True and call["total_tokens"] == 12_000
    assert float(board.get_task(task.id).cost_usd) == pytest.approx(call["cost_usd"])  # first run


def test_roster_cards_are_valid_for_claude_runtime() -> None:
    registry = load_registry(get_settings().cards_dir)
    for card in registry.all():
        if card.runtime == "claude":
            prompt = get_settings().cards_dir.parent / str(card.system_prompt)
            assert prompt.read_text(encoding="utf-8").strip()


# ---------------------------------------------------------------------- live


@pytest.mark.live
def test_live_planner_builds_a_sensible_tree(board: Board, project_id: uuid.UUID) -> None:
    """Real API: `uv run pytest -m live` (needs ANTHROPIC_API_KEY or `ant auth login`)."""
    settings = get_settings()
    registry = load_registry(settings.cards_dir)
    worker = Worker(
        registry.get("proje-muduru"),
        Board(get_sessionmaker()),
        registry=registry,
        options=RuntimeOptions(
            prompts_root=settings.cards_dir.parent,
            llm_mode="live",
            model=settings.default_model,
            effort=settings.llm_effort,
            api_key=settings.anthropic_api_key,
        ),
    )
    task = plan_task(
        board,
        project_id,
        input={
            "prompt": "Ekteki proje için teklif hazırla",
            "uploads": ["konveyor_hatti.zw1"],
            "expects_plan": True,
        },
    )
    worker.run_once()
    done = board.get_task(task.id)
    assert done.status is TaskStatus.done, done.error
    children = [t for t in board.list_tasks(project_id) if t.parent_id == task.id]
    capabilities = {t.capability for t in children}
    print(json.dumps([[t.title, t.capability] for t in children], ensure_ascii=False))
    assert "pricing.quote" in capabilities
    assert capabilities <= registry.capabilities()
    assert done.cost_usd > 0
