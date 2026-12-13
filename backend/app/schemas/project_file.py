"""Pydantic schemas of the Project File sections (docs/TASARIM.md §3.2).

Every write to a section, by an agent tool or by the board, is validated here first.
Schemas are deliberately strict (`extra="forbid"`): a typo from an LLM becomes a clear
validation error it can fix, not silently stored junk. `plc_ir` / `hmi_ir` stay open
until their own sprints (6 and 8) define the IR.
"""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from app.models import ProjectSection


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Section(_Strict):
    # Who/what produced the content (fake agents fill this; real agents may cite sources).
    provenance: dict[str, Any] | None = None


# ----------------------------------------------------------------------------- meta


class MetaSection(_Section):
    project_name: str | None = None
    customer: str | None = None
    standards: list[str] = Field(default_factory=list)
    plc_family: str | None = None  # e.g. "S7-1500"
    tia_version: str | None = None  # e.g. "V20"
    hmi: str | None = None  # e.g. "WinCC Unified"
    notes: str | None = None


# -------------------------------------------------------------------------- process


class ProcessStep(_Strict):
    order: int
    description: str
    station: str | None = None


class Station(_Strict):
    name: str
    description: str | None = None
    steps: list[ProcessStep] = Field(default_factory=list)


class ProcessSection(_Section):
    description: str | None = None
    stations: list[Station] = Field(default_factory=list)
    operating_modes: list[str] = Field(default_factory=list)  # otomatik, manuel, bakım ...


# -------------------------------------------------------------------------- io_list


class IOItem(_Strict):
    tag: str
    address: str | None = None  # %I0.0
    type: Literal["DI", "DO", "AI", "AO"]
    device: str | None = None
    description: str = ""
    source: str | None = None  # eplan:file#row
    safety_related: bool = False


class IOListSection(_Section):
    items: list[IOItem] = Field(default_factory=list)


# -------------------------------------------------------------------------- devices


class Device(_Strict):
    tag: str  # M01, Y12, B03
    kind: str  # motor, valve, sensor, drive ...
    description: str = ""
    order_number: str | None = None
    manufacturer: str | None = None
    datasheet_url: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    source: str | None = None


class DevicesSection(_Section):
    items: list[Device] = Field(default_factory=list)


# ------------------------------------------------------------------------------ bom


class BomItem(_Strict):
    item_no: int
    order_number: str | None = None
    manufacturer: str | None = None
    description: str
    qty: float = Field(gt=0)
    unit: str = "adet"
    unit_price: float | None = Field(default=None, ge=0)
    currency: str | None = None
    price_source: str | None = None
    price_date: date | None = None
    price_status: Literal["verified", "web_estimate", "missing"] = "missing"
    source: str | None = None

    @model_validator(mode="after")
    def _price_provenance(self) -> "BomItem":
        # CLAUDE.md rule 5: a price always carries its source and date.
        if self.unit_price is None:
            if self.price_status != "missing":
                raise ValueError("fiyatı olmayan kalemin price_status değeri 'missing' olmalı")
            return self
        missing = [
            name
            for name, value in (
                ("currency", self.currency),
                ("price_source", self.price_source),
                ("price_date", self.price_date),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"fiyatı olan kalemde {', '.join(missing)} zorunlu")
        if self.price_status == "missing":
            raise ValueError(
                "fiyatı olan kalemin price_status değeri 'verified' veya 'web_estimate' olmalı"
            )
        return self


class BomSection(_Section):
    items: list[BomItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------- quote


class QuoteSection(_Section):
    currency: str = "EUR"
    exchange_rates: dict[str, float] = Field(default_factory=dict)
    material_total: float | None = None
    labor_hours: dict[str, float] = Field(default_factory=dict)  # mühendislik, pano, devreye alma
    labor_rates: dict[str, float] = Field(
        default_factory=dict
    )  # saat ücreti, teklif para biriminde
    margin_percent: float | None = None
    valid_days: int | None = None
    notes: str | None = None


# ------------------------------------------------------------------- open questions


class OpenQuestion(_Strict):
    id: str
    question: str
    asked_by: str | None = None
    context: str | None = None
    answer: str | None = None
    answered_by: str | None = None


class OpenQuestionsSection(_Section):
    items: list[OpenQuestion] = Field(default_factory=list)


# ---------------------------------------------------------------------------- notes


class Note(_Strict):
    title: str
    body: str
    sources: list[str] = Field(default_factory=list)


class NotesSection(_Section):
    items: list[Note] = Field(default_factory=list)


class OpenIRSection(_Section):
    """Placeholder until the IR schema exists (plc_ir: Sprint 6, hmi_ir: Sprint 8)."""

    model_config = ConfigDict(extra="allow")


SECTION_MODELS: dict[ProjectSection, type[_Section]] = {
    ProjectSection.meta: MetaSection,
    ProjectSection.process: ProcessSection,
    ProjectSection.io_list: IOListSection,
    ProjectSection.devices: DevicesSection,
    ProjectSection.bom: BomSection,
    ProjectSection.plc_ir: OpenIRSection,
    ProjectSection.hmi_ir: OpenIRSection,
    ProjectSection.quote: QuoteSection,
    ProjectSection.open_questions: OpenQuestionsSection,
    ProjectSection.notes: NotesSection,
}


class SectionValidationError(ValueError):
    def __init__(self, section: ProjectSection, errors: list[str]) -> None:
        self.section = section
        self.errors = errors
        super().__init__(f"'{section.value}' bölümü geçersiz: " + "; ".join(errors))


def validate_section(section: ProjectSection, data: Any) -> dict[str, Any]:
    """Validate and normalise section data (JSON-ready). Raises SectionValidationError."""
    model = SECTION_MODELS[section]
    try:
        parsed = TypeAdapter(model).validate_python(data)
    except ValidationError as exc:
        raise SectionValidationError(
            section,
            [f"{'.'.join(map(str, e['loc'])) or '(bölüm)'}: {e['msg']}" for e in exc.errors()],
        ) from exc
    dumped: dict[str, Any] = parsed.model_dump(mode="json", exclude_none=True)
    return dumped


def section_json_schema(section: ProjectSection) -> dict[str, Any]:
    return SECTION_MODELS[section].model_json_schema()
