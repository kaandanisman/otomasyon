"""Built-in tools of the `claude` runtime.

A card lists tools by their card name (`project_file.read`); the model sees the API name
(`project_file__read`, API tool names cannot contain dots). A tool only exists for a run
when the card lists it AND it makes sense for the task (e.g. `project_file.write` needs a
section the task may write). Tools never talk to other agents: they read and stage changes
for the board and the Project File (CLAUDE.md rule 3).
"""

import json
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.agents.cards import AgentCard
from app.agents.executors import TaskContext
from app.agents.tool_names import PROPOSE_PLAN, READ, SAY, WRITE
from app.board.plan import plan_problems
from app.files.service import StagedArtifact
from app.models import ProjectSection
from app.schemas.project_file import SectionValidationError, validate_section
from app.schemas.task import TaskSpec


def api_name(card_name: str) -> str:
    return card_name.replace(".", "__")


class ToolInputError(Exception):
    """Returned to the model as an `is_error` tool result so it can correct itself."""


@dataclass
class RunState:
    """What one run has produced so far; committed by the board only on success."""

    outputs: dict[ProjectSection, Any] = field(default_factory=dict)
    plan: list[TaskSpec] | None = None
    plan_summary: str = ""
    artifacts: list[StagedArtifact] = field(default_factory=list)


@dataclass(frozen=True)
class Tool:
    card_name: str
    definition: dict[str, Any]
    activity: Callable[[dict[str, Any]], str]
    run: Callable[[dict[str, Any]], str]


def readable_sections(card: AgentCard) -> list[ProjectSection]:
    if "*" in card.reads:
        return list(ProjectSection)
    return [ProjectSection(s) for s in card.reads]


def writable_sections(card: AgentCard, task: TaskContext) -> list[ProjectSection]:
    return [s for s in task.output_sections if s in card.writes]


def build_tools(card: AgentCard, task: TaskContext, state: RunState) -> list[Tool]:
    tools: list[Tool] = []
    listed = set(card.tools)
    if READ in listed and readable_sections(card):
        tools.append(_read_tool(card, task, state))
    if WRITE in listed and writable_sections(card, task):
        tools.append(_write_tool(card, task, state))
    if SAY in listed:
        tools.append(_say_tool(task))
    if PROPOSE_PLAN in listed and task.known_capabilities and task.input.get("expects_plan"):
        tools.append(_plan_tool(task, state))
    from app.agents.office_tools import build_office_tools

    tools.extend(build_office_tools(card, task, state))
    return tools


def current_section(task: TaskContext, state: RunState, section: ProjectSection) -> Any:
    """This run's staged data for a section, else the committed one, else None."""
    if section in state.outputs:
        return state.outputs[section]
    found = task.read_section(section)
    return None if found is None else found[1]


# --------------------------------------------------------------------------- read


def _read_tool(card: AgentCard, task: TaskContext, state: RunState) -> Tool:
    sections = readable_sections(card)

    def run(args: dict[str, Any]) -> str:
        section = _section_arg(args, sections)
        if section in state.outputs:
            return _json(
                {
                    "section": section.value,
                    "note": "Bu görevde yazdığın, henüz kaydedilmemiş hâli",
                    "data": state.outputs[section],
                }
            )
        found = task.read_section(section)
        if found is None:
            return _json({"section": section.value, "revision": 0, "data": None})
        revision, data = found
        return _json({"section": section.value, "revision": revision, "data": data})

    return Tool(
        card_name=READ,
        definition={
            "name": api_name(READ),
            "description": (
                "Proje Dosyası'nın bir bölümünün son revizyonunu okur. Bölüm hiç "
                "yazılmamışsa data null döner."
            ),
            "strict": True,
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"section": {"type": "string", "enum": [s.value for s in sections]}},
                "required": ["section"],
            },
        },
        activity=lambda a: f"Proje Dosyası okunuyor: {a.get('section', '?')}",
        run=run,
    )


# -------------------------------------------------------------------------- write


def _write_tool(card: AgentCard, task: TaskContext, state: RunState) -> Tool:
    sections = writable_sections(card, task)

    def run(args: dict[str, Any]) -> str:
        section = _section_arg(args, sections)
        data = args.get("data")
        if not isinstance(data, dict):
            raise ToolInputError("data bir JSON nesnesi olmalı")
        try:
            state.outputs[section] = validate_section(section, data)
        except SectionValidationError as exc:
            raise ToolInputError(
                "Doğrulama hatası, düzeltip tekrar yaz:\n- " + "\n- ".join(exc.errors)
            ) from exc
        return (
            f"'{section.value}' bölümü doğrulandı; görev bitince kaydedilecek. "
            "Aynı bölümü tekrar yazarsan bu hâli tamamen değiştirilir."
        )

    return Tool(
        card_name=WRITE,
        definition={
            "name": api_name(WRITE),
            "description": (
                "Proje Dosyası'nın bir bölümünü baştan yazar (tam içerik, yama değil). "
                "Veri bölüm şemasına göre doğrulanır; hata dönerse düzeltip tekrar çağır. "
                "Değişiklikler görev başarıyla bitince tek seferde kaydedilir."
            ),
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "section": {"type": "string", "enum": [s.value for s in sections]},
                    "data": {"type": "object", "description": "Bölümün tam içeriği"},
                },
                "required": ["section", "data"],
            },
        },
        activity=lambda a: f"Proje Dosyası'na yazılıyor: {a.get('section', '?')}",
        run=run,
    )


# ---------------------------------------------------------------------------- say


def _say_tool(task: TaskContext) -> Tool:
    def run(args: dict[str, Any]) -> str:
        text = str(args.get("text", "")).strip()
        if not text:
            raise ToolInputError("text boş olamaz")
        task.say(text[:280])
        return "ok"

    return Tool(
        card_name=SAY,
        definition={
            "name": api_name(SAY),
            "description": (
                "Ofiste masanın üstünde konuşma balonu olarak görünen kısa bir Türkçe cümle "
                "(ne yaptığını anlat, en fazla bir cümle). Arada bir kullan, her adımda değil."
            ),
            "strict": True,
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
        activity=lambda a: "",
        run=run,
    )


# ------------------------------------------------------------------- propose_plan


def _plan_tool(task: TaskContext, state: RunState) -> Tool:
    capabilities = sorted(task.known_capabilities)
    sections = [s.value for s in ProjectSection]

    def run(args: dict[str, Any]) -> str:
        raw_tasks = args.get("tasks")
        if not isinstance(raw_tasks, list):
            raise ToolInputError("tasks bir liste olmalı")
        specs: list[TaskSpec] = []
        errors: list[str] = []
        for index, raw in enumerate(raw_tasks, start=1):
            try:
                specs.append(_plan_item(raw, task.approval_capabilities))
            except (ValidationError, ToolInputError, TypeError) as exc:
                errors.append(f"{index}. görev: {_short_error(exc)}")
        if not errors:
            errors = plan_problems(
                specs, known_capabilities=task.known_capabilities, limits=task.plan_limits
            )
        if errors:
            raise ToolInputError(
                "Plan reddedildi, düzeltip propose_plan'ı tekrar çağır:\n- " + "\n- ".join(errors)
            )
        state.plan = specs
        state.plan_summary = str(args.get("summary", ""))
        return (
            f"Plan kabul edildi: {len(specs)} görev. Görev bitince panoya eklenecek. "
            "Yeni bir propose_plan çağrısı bu planın yerine geçer."
        )

    item_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "key": {"type": "string", "description": "Plan içinde benzersiz kısa ad (ör. bom)"},
            "title": {"type": "string", "description": "Kısa Türkçe görev başlığı"},
            "capability": {"type": "string", "enum": capabilities},
            "instructions": {
                "type": "string",
                "description": "Görevi üstlenecek ajana yönelik net talimat",
            },
            "output_sections": {
                "type": "array",
                "items": {"type": "string", "enum": sections},
                "description": "Görevin yazacağı Proje Dosyası bölümleri",
            },
            "depends_on": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Önce bitmesi gereken görevlerin key değerleri",
            },
            "requires_approval": {
                "type": "boolean",
                "description": "Sonuç insan onayı olmadan kesinleşmesin mi (güvenlik vb.)",
            },
            "priority": {"type": "integer", "description": "Yüksek sayı önce (varsayılan 0)"},
        },
        "required": [
            "key",
            "title",
            "capability",
            "instructions",
            "output_sections",
            "depends_on",
            "requires_approval",
            "priority",
        ],
    }
    return Tool(
        card_name=PROPOSE_PLAN,
        definition={
            "name": api_name(PROPOSE_PLAN),
            "description": (
                "İşi görev panosuna konacak görevlere böler. Her görev tek bir yeteneğe "
                "(capability) aittir; bağımlılıklar aynı plandaki key değerleriyle verilir. "
                f"En fazla {task.plan_limits.max_tasks_per_plan} görev."
            ),
            "strict": True,
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "summary": {"type": "string", "description": "Planın 1-3 cümlelik özeti"},
                    "tasks": {"type": "array", "items": item_schema},
                },
                "required": ["summary", "tasks"],
            },
        },
        activity=lambda a: f"Görev planı hazırlanıyor ({len(a.get('tasks') or [])} görev)",
        run=run,
    )


def _plan_item(raw: Any, approval_capabilities: Collection[str]) -> TaskSpec:
    if not isinstance(raw, dict):
        raise ToolInputError("görev bir JSON nesnesi olmalı")
    capability = raw.get("capability")
    return TaskSpec.model_validate(
        {
            "key": raw.get("key"),
            "title": raw.get("title"),
            "capability": capability,
            "input": {"instructions": raw.get("instructions", "")},
            "output_sections": raw.get("output_sections", []),
            "depends_on": raw.get("depends_on", []),
            "priority": raw.get("priority", 0),
            # CLAUDE.md rule 2: a capability a card marks as approval-bound always needs one.
            "requires_approval": bool(raw.get("requires_approval"))
            or capability in approval_capabilities,
        }
    )


# ------------------------------------------------------------------------ helpers


def _section_arg(args: dict[str, Any], allowed: list[ProjectSection]) -> ProjectSection:
    value = args.get("section")
    for section in allowed:
        if section.value == value:
            return section
    raise ToolInputError(
        f"Bu bölüme erişim yok: {value!r}. İzinli bölümler: {', '.join(s.value for s in allowed)}"
    )


def _short_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(map(str, e['loc'])) or '(görev)'}: {e['msg']}" for e in exc.errors()
        )
    return str(exc)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
