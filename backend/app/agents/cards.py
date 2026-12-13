"""Agent cards: one YAML file per agent in `agents/cards/` (docs/TASARIM.md §5).

Adding an agent = adding a card (+ prompt). Nothing in the code may special-case an agent id.
A broken card must stop startup with a message that names the file and the field.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.agents.tool_names import BUILTIN_TOOLS
from app.models import ProjectSection
from app.schemas.common import Capability
from app.schemas.task import TaskSpec

AgentId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*$", max_length=64)]
Runtime = Literal["fake", "claude"]


class CardLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_tokens_per_task: int = Field(default=200_000, gt=0)
    max_tool_calls: int = Field(default=60, gt=0)


class FakeToolCall(BaseModel):
    """A tool the fake runs after staging its outputs (e.g. create the quote Excel)."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    input: dict[str, Any] = Field(default_factory=dict)


class FakeBehavior(BaseModel):
    """Behaviour of a `runtime: fake` agent: wait, then write fixed results."""

    model_config = ConfigDict(extra="forbid")

    duration_seconds: float = Field(default=1.0, ge=0)
    result_summary: str = "Sahte ajan görevi tamamladı"
    used_tokens: int = Field(default=0, ge=0)
    # Extra data merged into every output section the task asks for.
    outputs: dict[ProjectSection, dict[str, Any]] = Field(default_factory=dict)
    # Speech bubbles spread evenly over the run; "{title}" is replaced by the task title.
    speech: list[str] = Field(default_factory=list)
    # Test hook: fail this many times before succeeding.
    fail_times: int = Field(default=0, ge=0)
    # Child tasks the run creates (a fake Proje Müdürü's plan); keys link dependencies.
    new_tasks: list[TaskSpec] = Field(default_factory=list)
    # Card tools to call once outputs are staged; failures become warnings in the summary.
    tool_calls: list[FakeToolCall] = Field(default_factory=list)


class AgentCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: AgentId
    name: str = Field(min_length=1)
    room: str = Field(min_length=1)
    avatar: str = "default"
    runtime: Runtime = "claude"
    model: str | None = None
    system_prompt: str | None = None
    capabilities: list[Capability] = Field(min_length=1)
    reads: list[ProjectSection | Literal["*"]] = Field(default_factory=list)
    writes: list[ProjectSection] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    approval_required_for: list[str] = Field(default_factory=list)
    limits: CardLimits = Field(default_factory=CardLimits)
    workers: int = Field(default=1, ge=0, le=32)
    fake: FakeBehavior | None = None

    @model_validator(mode="after")
    def _runtime_config(self) -> "AgentCard":
        # A claude card may also carry a `fake` block: it runs instead of the model when
        # LLM_MODE=fake (development without an API key, browser tests).
        if self.runtime == "fake" and self.fake is None:
            self.fake = FakeBehavior()
        if self.runtime == "claude":
            if self.system_prompt is None:
                raise ValueError("runtime: claude olan kartın system_prompt dosyası olmalı")
            unknown = sorted(set(self.tools) - BUILTIN_TOOLS)
            if unknown:
                raise ValueError(
                    "çalışma ortamında olmayan araç(lar): "
                    + ", ".join(unknown)
                    + " (mevcut: "
                    + ", ".join(sorted(BUILTIN_TOOLS))
                    + ")"
                )
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("capabilities listesinde tekrar var")
        return self


class CardLoadError(Exception):
    """Raised when one or more cards are invalid. The message lists every problem."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("Ajan kartları yüklenemedi:\n  - " + "\n  - ".join(problems))


class AgentRegistry:
    """The set of agents known to the office, built only from cards."""

    def __init__(self, cards: Iterable[AgentCard]) -> None:
        self._cards = {card.id: card for card in cards}

    def __contains__(self, agent_id: object) -> bool:
        return agent_id in self._cards

    def __len__(self) -> int:
        return len(self._cards)

    def get(self, agent_id: str) -> AgentCard:
        try:
            return self._cards[agent_id]
        except KeyError:
            raise KeyError(f"Kartı olmayan ajan: {agent_id}") from None

    def all(self) -> list[AgentCard]:
        return sorted(self._cards.values(), key=lambda c: c.id)

    def capabilities(self) -> set[str]:
        return {cap for card in self._cards.values() for cap in card.capabilities}

    def agents_for(self, capability: str) -> list[AgentCard]:
        return [c for c in self.all() if capability in c.capabilities]


def load_card(path: Path, prompts_root: Path | None = None) -> AgentCard:
    """Parse and validate one card file. Raises CardLoadError naming the file."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CardLoadError([f"{path.name}: YAML okunamadı: {exc}"]) from exc
    if not isinstance(raw, dict):
        raise CardLoadError([f"{path.name}: kart bir YAML eşlemesi (mapping) olmalı"])
    try:
        card = AgentCard.model_validate(raw)
    except ValidationError as exc:
        raise CardLoadError(
            [
                f"{path.name}: {'.'.join(map(str, err['loc'])) or '(kart)'}: {err['msg']}"
                for err in exc.errors()
            ]
        ) from exc
    if card.id != path.stem:
        raise CardLoadError([f"{path.name}: dosya adı kart id'si ile aynı olmalı ({card.id}.yaml)"])
    if card.system_prompt is not None:
        root = prompts_root if prompts_root is not None else path.parent.parent
        if not (root / card.system_prompt).is_file():
            raise CardLoadError(
                [f"{path.name}: system_prompt dosyası bulunamadı: {card.system_prompt}"]
            )
    return card


def load_registry(cards_dir: Path, prompts_root: Path | None = None) -> AgentRegistry:
    """Load every `*.yaml` card in `cards_dir`, collecting all errors before raising."""
    if not cards_dir.is_dir():
        raise CardLoadError([f"Kart klasörü bulunamadı: {cards_dir}"])
    problems: list[str] = []
    cards: list[AgentCard] = []
    for path in sorted([*cards_dir.glob("*.yaml"), *cards_dir.glob("*.yml")]):
        try:
            cards.append(load_card(path, prompts_root))
        except CardLoadError as exc:
            problems.extend(exc.problems)
    seen: set[str] = set()
    for card in cards:
        if card.id in seen:
            problems.append(f"{card.id}: aynı id ile birden fazla kart var")
        seen.add(card.id)
    if problems:
        raise CardLoadError(problems)
    return AgentRegistry(cards)
