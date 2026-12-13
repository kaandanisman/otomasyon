"""Sprint 4: the reader / researcher / pricing agents with their tools (scripted LLM)."""

import json
import uuid
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from app.agents.cards import AgentRegistry, load_registry
from app.agents.executors import FakeExecutor, RuntimeOptions
from app.agents.worker import Worker
from app.board.service import Board
from app.config import get_settings
from app.files.service import FileStore, absolute
from app.llm import LLMRequest, LLMResponse, ScriptedLLMClient
from app.llm.fake import final_text, tool_call, web_search
from app.models import ProjectSection, TaskStatus
from app.schemas.task import TaskSpec
from mcp_servers.pricing_db import import_file

FIXTURES = Path(__file__).parent / "fixtures" / "projects"


@pytest.fixture
def roster() -> AgentRegistry:
    return load_registry(get_settings().cards_dir)


@pytest.fixture
def project_id(board: Board) -> uuid.UUID:
    return board.create_project("Sprint 4").id


def worker_for(
    roster: AgentRegistry, board: Board, agent: str, client: ScriptedLLMClient, **opts: Any
) -> Worker:
    options = RuntimeOptions(
        prompts_root=get_settings().cards_dir.parent, llm_client=client, **opts
    )
    return Worker(roster.get(agent), board, poll_interval=0.05, registry=roster, options=options)


def add_task(
    board: Board, project_id: uuid.UUID, capability: str, sections: list[str]
) -> uuid.UUID:
    spec = TaskSpec(
        title=f"{capability} görevi",
        capability=capability,
        output_sections=[ProjectSection(s) for s in sections],
    )
    [task] = board.create_tasks(project_id, [spec])
    return task.id


def last_tool_result(request: LLMRequest) -> dict[str, Any]:
    content = request.messages[-1]["content"]
    assert isinstance(content, list)
    return dict(content[-1])


def tool_names(request: LLMRequest) -> list[str]:
    return [str(t["name"]) for t in request.tools]


def upload(board: Board, project_id: uuid.UUID, *paths: Path) -> None:
    store = FileStore(board.sessions)
    for path in paths:
        store.save_upload(project_id, path.name, path.read_bytes())


# ------------------------------------------------------------------ proje-okuyucu


def test_reader_reads_uploaded_parts_list_and_writes_bom(
    board: Board, project_id: uuid.UUID, roster: AgentRegistry
) -> None:
    upload(board, project_id, FIXTURES / "konveyor" / "teileliste.xml")
    task_id = add_task(board, project_id, "bom.extract", ["bom"])

    def first(request: LLMRequest) -> LLMResponse:
        brief = request.messages[0]["content"]
        assert "teileliste.xml" in brief  # the brief lists the uploads
        names = tool_names(request)
        assert "eplan_reader__read_parts_list" in names and "pricing_db__lookup" not in names
        [schema] = [t for t in request.tools if t["name"] == "eplan_reader__read_parts_list"]
        assert schema["input_schema"]["properties"]["file"]["enum"] == ["teileliste.xml"]
        return tool_call("eplan_reader__read_parts_list", {"file": "../../etc/passwd"})

    def second(request: LLMRequest) -> LLMResponse:
        result = last_tool_result(request)
        assert result.get("is_error") is True  # only the project's own uploads
        return tool_call("eplan_reader__read_parts_list", {"file": "teileliste.xml"})

    def third(request: LLMRequest) -> LLMResponse:
        parsed = json.loads(last_tool_result(request)["content"])
        items = [
            {
                "item_no": i,
                "order_number": line["order_number"],
                "manufacturer": line["manufacturer"],
                "description": line["description"] or "-",
                "qty": line["qty"],
                "unit": line["unit"],
                "source": ", ".join(line["sources"]),
            }
            for i, line in enumerate(parsed["bom"], start=1)
        ]
        return tool_call("project_file__write", {"section": "bom", "data": {"items": items}})

    client = ScriptedLLMClient([first, second, third, final_text("BOM yazıldı.")])
    assert worker_for(roster, board, "proje-okuyucu", client).run_once()
    assert board.get_task(task_id).status == TaskStatus.done
    found = board.read_section(project_id, ProjectSection.bom)
    assert found is not None
    items = found[1]["items"]
    assert len(items) >= 5 and all(i["price_status"] == "missing" for i in items)
    assert all(i["source"].startswith("teileliste.xml#") for i in items)


# ------------------------------------------------------------------ fiyatlandirma


def committed_bom(board: Board, project_id: uuid.UUID) -> None:
    task_id = add_task(board, project_id, "bom.extract", ["bom"])
    board.claim(agent_id="x", capabilities=["bom.extract"], worker_id="w", lease_seconds=30)
    items = [
        {
            "item_no": 1,
            "order_number": "SIE.3RV2011-1HA10",
            "description": "Motor koruma",
            "qty": 3,
        },
        {"item_no": 2, "order_number": "6ES7215-1AG40-0XB0", "description": "CPU", "qty": 1},
        {"item_no": 3, "order_number": "YOK-999", "description": "Bilinmeyen", "qty": 2},
    ]
    board.complete(
        task_id, "w", result_summary="ok", outputs={ProjectSection.bom: {"items": items}}
    )


def test_pricing_agent_prices_from_db_and_creates_quote_excel(
    board: Board, project_id: uuid.UUID, roster: AgentRegistry
) -> None:
    with board.sessions.begin() as s:
        import_file(s, FIXTURES / "fiyat_listesi.csv", source="Test listesi 2026-10")
    committed_bom(board, project_id)
    task_id = add_task(board, project_id, "pricing.quote", ["bom", "quote"])
    seen: dict[str, Any] = {}

    def lookup(request: LLMRequest) -> LLMResponse:
        names = tool_names(request)
        assert "web_search" in names and "excel_writer__create_quote" in names
        [search] = [t for t in request.tools if t["name"] == "web_search"]
        assert search["type"] == "web_search_20260318"
        return tool_call(
            "pricing_db__lookup",
            {"order_numbers": ["SIE.3RV2011-1HA10", "6ES7215-1AG40-0XB0", "YOK-999"]},
        )

    def too_early(request: LLMRequest) -> LLMResponse:
        seen["prices"] = json.loads(last_tool_result(request)["content"])
        return tool_call("excel_writer__create_quote", {"filename": "teklif.xlsx"})

    def write_bom(request: LLMRequest) -> LLMResponse:
        result = last_tool_result(request)
        assert result.get("is_error") is True and "quote" in result["content"]
        bom = board.read_section(project_id, ProjectSection.bom)
        assert bom is not None
        items = []
        for item, price in zip(bom[1]["items"], seen["prices"], strict=True):
            if price["found"]:
                item = item | {
                    k: price[k] for k in ("unit_price", "currency", "price_source", "price_date")
                }
                item["price_status"] = "verified"
            items.append(item)
        return tool_call("project_file__write", {"section": "bom", "data": {"items": items}})

    def write_quote(request: LLMRequest) -> LLMResponse:
        quote = {"currency": "EUR", "labor_hours": {"Mühendislik": 8}, "margin_percent": 15}
        return tool_call("project_file__write", {"section": "quote", "data": quote})

    def excel(request: LLMRequest) -> LLMResponse:
        return tool_call("excel_writer__create_quote", {"filename": "Teklif Konveyör"})

    def done(request: LLMRequest) -> LLMResponse:
        report = json.loads(last_tool_result(request)["content"])
        assert report["unpriced_lines"] == 1 and report["lines"] == 3
        return final_text("2 kalem doğrulandı, 1 kalem fiyatsız.")

    client = ScriptedLLMClient([lookup, too_early, write_bom, write_quote, excel, done])
    assert worker_for(roster, board, "fiyatlandirma", client).run_once()
    assert board.get_task(task_id).status == TaskStatus.done

    prices = seen["prices"]
    assert [p["found"] for p in prices] == [True, True, False]
    assert prices[0]["price_source"] == "pricing_db: Test listesi 2026-10"

    [artifact] = FileStore(board.sessions).list_artifacts(project_id)
    assert artifact.kind == "quote_excel" and artifact.task_id == task_id
    assert artifact.filename == "Teklif_Konvey_r.xlsx"  # ASCII-safe on disk
    book = openpyxl.load_workbook(absolute(artifact.path))
    sheet = book["Malzeme"]
    assert str(sheet["K5"].value).startswith("=SUM(")  # totals are formulas
    header = [c.value for c in sheet[1]]
    column = header.index("Durum") + 1
    statuses = [sheet.cell(row=r, column=column).value for r in range(2, 5)]
    assert statuses.count("Fiyat yok") == 1


def test_pricing_fake_mode_creates_excel_without_api(
    board: Board, project_id: uuid.UUID, roster: AgentRegistry
) -> None:
    task_id = add_task(board, project_id, "pricing.quote", ["bom", "quote"])
    client = ScriptedLLMClient([])  # must not be called
    worker = worker_for(roster, board, "fiyatlandirma", client, llm_mode="fake")
    card = roster.get("fiyatlandirma")
    assert card.fake is not None
    fast = card.model_copy(update={"fake": card.fake.model_copy(update={"duration_seconds": 0})})
    worker.executor = FakeExecutor(fast)
    assert worker.run_once()
    assert board.get_task(task_id).status == TaskStatus.done
    [artifact] = FileStore(board.sessions).list_artifacts(project_id)
    assert artifact.filename == "teklif.xlsx" and absolute(artifact.path).stat().st_size > 0


# ------------------------------------------------------------------ arastirmaci


def test_researcher_web_search_pause_turn_and_container(
    board: Board, project_id: uuid.UUID, roster: AgentRegistry
) -> None:
    task_id = add_task(board, project_id, "research.component", ["notes"])

    def resumed(request: LLMRequest) -> LLMResponse:
        # pause_turn: the paused assistant turn is sent back as is, no "continue" message.
        assert request.messages[-1]["role"] == "assistant"
        assert request.container == "cont_1"
        return web_search("3RV2011 datasheet", searches=2)

    def write(request: LLMRequest) -> LLMResponse:
        note = {"title": "3RV2011", "body": "5.5-8 A", "sources": ["https://example.com/p"]}
        return tool_call("project_file__write", {"section": "notes", "data": {"items": [note]}})

    client = ScriptedLLMClient(
        [
            web_search("3RV2011 datasheet", pause=True, container="cont_1"),
            resumed,
            write,
            final_text("Not yazıldı."),
        ]
    )
    assert worker_for(roster, board, "arastirmaci", client).run_once()
    task = board.get_task(task_id)
    assert task.status == TaskStatus.done
    calls = [e.payload for e in board.list_events(project_id) if e.type == "llm.call"]
    assert sum(c["web_search_requests"] for c in calls) == 3
    assert calls[0]["tools"] == ["web_search"] and calls[0]["stop_reason"] == "pause_turn"
    # Web search is billed per search on top of tokens.
    assert calls[0]["cost_usd"] > calls[2]["cost_usd"]
