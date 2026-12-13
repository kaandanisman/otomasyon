"""Office tools backed by `mcp_servers/` and `generators/`: EPLAN files, prices, Excel.

The functions are the same ones the MCP servers expose; inside the office they are called
in-process (no subprocess per task). Files are addressed by their upload name and
resolved only inside the task's own project.
"""

import json
from datetime import datetime
from typing import Any

from app.agents.cards import AgentCard
from app.agents.executors import TaskContext
from app.agents.tool_names import EPLAN_INSPECT, EPLAN_PARTS, EPLAN_PLC, EXCEL_QUOTE, PRICE_LOOKUP
from app.agents.tools import RunState, Tool, ToolInputError, api_name, current_section
from app.files.service import StagedArtifact, artifact_target, safe_filename
from app.models import ProjectSection
from generators.excel import write_quote
from mcp_servers.eplan_reader import ReadError, inspect_file, read_parts_list, read_plc_assignment

MAX_LOOKUP = 200

INSPECT_DOC = (
    "Bir yüklenen dosyanın türünü (parça listesi / PLC atama listesi), sütunlarını ve ilk "
    "satırlarını gösterir. Hangi okuyucunun uygun olduğunu anlamak için önce bunu kullan."
)
PARTS_DOC = (
    "EPLAN parça listesini (XML/CSV/XLSX) okur: sipariş numarası bazında toplanmış BOM "
    "satırları, cihaz satırları ve uyarılar. Her satır kaynak dosya#satır referansı taşır."
)
PLC_DOC = (
    "PLC atama listesini okur: IEC adresli (%I0.0, %IW64) I/O kalemleri, DI/DO/AI/AO türü, "
    "cihaz ve açıklama; boş kanallar atlanır, çakışan adresler uyarı olarak döner."
)


def build_office_tools(card: AgentCard, task: TaskContext, state: RunState) -> list[Tool]:
    listed = set(card.tools)
    tools: list[Tool] = []
    uploads = sorted(set(task.list_uploads()))
    file_tools = [
        (EPLAN_INSPECT, inspect_file, INSPECT_DOC, "Dosya inceleniyor"),
        (EPLAN_PARTS, read_parts_list, PARTS_DOC, "Parça listesi okunuyor"),
        (EPLAN_PLC, read_plc_assignment, PLC_DOC, "PLC atama listesi okunuyor"),
    ]
    if uploads:
        for name, function, description, activity in file_tools:
            if name in listed:
                tools.append(_file_tool(task, name, function, description, activity, uploads))
    if PRICE_LOOKUP in listed:
        tools.append(_price_tool(task))
    if EXCEL_QUOTE in listed:
        tools.append(_excel_tool(task, state))
    return tools


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _file_tool(
    task: TaskContext,
    name: str,
    function: Any,
    description: str,
    activity: str,
    uploads: list[str],
) -> Tool:
    def run(args: dict[str, Any]) -> str:
        file = str(args.get("file", ""))
        if file not in uploads:
            raise ToolInputError(f"Yüklenen dosyalar arasında yok: {file!r}. Mevcut: {uploads}")
        try:
            return _json(function(task.upload_path(file)))
        except ReadError as exc:
            raise ToolInputError(str(exc)) from exc

    return Tool(
        card_name=name,
        definition={
            "name": api_name(name),
            "description": description,
            "strict": True,
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"file": {"type": "string", "enum": uploads}},
                "required": ["file"],
            },
        },
        activity=lambda a: f"{activity}: {a.get('file', '?')}",
        run=run,
    )


def _price_tool(task: TaskContext) -> Tool:
    def run(args: dict[str, Any]) -> str:
        numbers = [str(n).strip() for n in args.get("order_numbers") or [] if str(n).strip()]
        if not numbers:
            raise ToolInputError("order_numbers boş olamaz")
        if len(numbers) > MAX_LOOKUP:
            raise ToolInputError(f"Tek seferde en fazla {MAX_LOOKUP} sipariş numarası")
        return _json(task.lookup_prices(numbers))

    return Tool(
        card_name=PRICE_LOOKUP,
        definition={
            "name": api_name(PRICE_LOOKUP),
            "description": (
                "Kendi fiyat listemizde sipariş numaralarını arar (üretici öneki ve boşluklar "
                "önemsizdir). Bulunanlar fiyat, para birimi, kaynak ve tarih ile döner; bu "
                "alanları BOM'a aynen yaz (price_status: verified)."
            ),
            "strict": True,
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"order_numbers": {"type": "array", "items": {"type": "string"}}},
                "required": ["order_numbers"],
            },
        },
        activity=lambda a: f"Fiyat listesinde aranıyor ({len(a.get('order_numbers') or [])} kalem)",
        run=run,
    )


def _excel_tool(task: TaskContext, state: RunState) -> Tool:
    def run(args: dict[str, Any]) -> str:
        bom = current_section(task, state, ProjectSection.bom)
        quote = current_section(task, state, ProjectSection.quote)
        missing = [n for n, v in (("bom", bom), ("quote", quote)) if not v]
        if missing:
            raise ToolInputError(
                f"Önce şu bölüm(ler) yazılmalı: {', '.join(missing)} (project_file__write)"
            )
        meta = current_section(task, state, ProjectSection.meta) or {}
        filename = safe_filename(str(args.get("filename") or "teklif.xlsx"))
        if not filename.endswith(".xlsx"):
            filename += ".xlsx"
        relative, path = artifact_target(task.project_id, filename)
        write_quote(path, bom=bom, quote=quote, meta=meta, generated_at=datetime.now())
        staged = StagedArtifact(
            kind="quote_excel", filename=filename, path=relative, size=path.stat().st_size
        )
        state.artifacts = [a for a in state.artifacts if a.filename != filename] + [staged]
        unpriced = sum(1 for i in bom.get("items", []) if i.get("unit_price") is None)
        unverified = sum(1 for i in bom.get("items", []) if i.get("price_status") == "web_estimate")
        return _json(
            {
                "file": filename,
                "lines": len(bom.get("items", [])),
                "unpriced_lines": unpriced,
                "unverified_lines": unverified,
                "note": "Görev bitince projenin çıktılarına eklenecek.",
            }
        )

    return Tool(
        card_name=EXCEL_QUOTE,
        definition={
            "name": api_name(EXCEL_QUOTE),
            "description": (
                "bom ve quote bölümlerinden formüllü teklif Excel'i üretir (Malzeme, İşçilik, "
                "Özet, Parametreler). Toplamları sen hesaplama: Excel formülle hesaplar. "
                "Önce bom ve quote bölümlerini yaz."
            ),
            "strict": True,
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"filename": {"type": "string", "description": "ör. teklif.xlsx"}},
                "required": ["filename"],
            },
        },
        activity=lambda a: "Teklif Excel'i hazırlanıyor",
        run=run,
    )
