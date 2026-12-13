"""Executors run one task for one agent. The card's `runtime` picks the executor.

`fake` waits and writes fixed results; `claude` runs the model in a tool loop
(app.agents.claude_executor). New runtimes register in EXECUTOR_FACTORIES; agents
themselves are never special-cased.
"""

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from app.agents.cards import AgentCard, FakeBehavior
from app.board.plan import PlanLimits
from app.files.service import StagedArtifact
from app.llm.types import TokenUsage, UsageIteration
from app.models import ProjectSection
from app.schemas.task import TaskSpec

if TYPE_CHECKING:
    from app.llm import LLMClient


def _noop(*args: Any, **kwargs: Any) -> None:
    return None


def _no_section(section: ProjectSection) -> tuple[int, Any] | None:
    return None


def _no_upload(name: str) -> Path:
    raise FileNotFoundError(name)


def _no_prices(order_numbers: list[str]) -> list[dict[str, Any]]:
    return [{"order_number": n, "found": False} for n in order_numbers]


@dataclass(frozen=True)
class TaskContext:
    task_id: uuid.UUID
    project_id: uuid.UUID
    title: str
    capability: str
    input: dict[str, Any]
    output_sections: list[ProjectSection]
    attempt: int
    # Set when the worker loses its lease or is shutting down; executors must stop.
    cancelled: threading.Event
    # Short "what I'm doing now" sentence -> `agent.speech` event (speech bubble in the office).
    say: Callable[[str], None] = _noop
    # Current activity line on the agent's desk -> `agent.status` (working, activity).
    set_activity: Callable[[str], None] = _noop
    # Latest committed (revision, data) of a Project File section, or None.
    read_section: Callable[[ProjectSection], tuple[int, Any] | None] = _no_section
    # Audit one model call -> `llm.call` event.
    record_llm_call: Callable[[dict[str, Any]], None] = _noop
    # Token budget of the task and what earlier attempts already used.
    budget_tokens: int = 200_000
    used_tokens: int = 0
    # Capabilities the office has (for plans) and those whose results need approval.
    known_capabilities: frozenset[str] = frozenset()
    approval_capabilities: frozenset[str] = frozenset()
    plan_limits: PlanLimits = field(default_factory=PlanLimits)
    # Files the user uploaded to the project: names, and a name -> local path resolver.
    list_uploads: Callable[[], list[str]] = list
    upload_path: Callable[[str], Path] = _no_upload
    # Our own price list (pricing_db): order numbers -> price records.
    lookup_prices: Callable[[list[str]], list[dict[str, Any]]] = _no_prices


@dataclass
class ExecutionResult:
    result_summary: str
    outputs: dict[ProjectSection, Any] = field(default_factory=dict)
    used_tokens: int = 0
    cost_usd: float = 0.0
    # Child tasks to put on the board when this task completes (a plan).
    new_tasks: list[TaskSpec] = field(default_factory=list)
    # Files produced by the run (already on disk); registered when the task completes.
    artifacts: list[StagedArtifact] = field(default_factory=list)


class TaskCancelledError(Exception):
    pass


class ExecutorError(Exception):
    """A run failed. `retryable=False` fails the task immediately."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = True,
        used_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.used_tokens = used_tokens
        self.cost_usd = cost_usd


class Executor(Protocol):
    def run(self, task: TaskContext) -> ExecutionResult: ...


class FakeExecutor:
    """Waits `duration_seconds`, then writes a fixed result for each output section."""

    def __init__(
        self,
        card: AgentCard,
        behavior: FakeBehavior | None = None,
        *,
        model: str = "claude-opus-5-5",
    ) -> None:
        self._card = card
        self._behavior = behavior or card.fake or FakeBehavior()
        self._model = card.model or model

    def run(self, task: TaskContext) -> ExecutionResult:
        lines = self._behavior.speech
        step = self._behavior.duration_seconds / (len(lines) + 1)
        for line in lines:
            if task.cancelled.wait(step):
                raise TaskCancelledError()
            task.say(line.format(title=task.title))
        if task.cancelled.wait(step if lines else self._behavior.duration_seconds):
            raise TaskCancelledError()
        if task.attempt <= self._behavior.fail_times:
            raise ExecutorError(f"Sahte hata (deneme {task.attempt})")
        outputs: dict[ProjectSection, Any] = {}
        for section in task.output_sections:
            outputs[section] = {
                "provenance": {
                    "fake": True,
                    "agent": self._card.id,
                    "task_id": str(task.task_id),
                    "task_title": task.title,
                },
                **self._behavior.outputs.get(section, {}),
            }
        cost = self._simulated_usage(task)
        summary = self._behavior.result_summary
        artifacts: list[StagedArtifact] = []
        if self._behavior.tool_calls:
            notes, artifacts = self._run_tools(task, outputs)
            summary = " ".join([summary, *notes])
        return ExecutionResult(
            result_summary=summary,
            artifacts=artifacts,
            outputs=outputs,
            used_tokens=self._behavior.used_tokens,
            cost_usd=cost,
            # Only a task that asks for a plan gets one (not e.g. the same agent's review).
            new_tasks=[sp.model_copy() for sp in self._behavior.new_tasks]
            if task.input.get("expects_plan")
            else [],
        )

    def _run_tools(
        self, task: TaskContext, outputs: dict[ProjectSection, Any]
    ) -> tuple[list[str], list[StagedArtifact]]:
        from app.agents.tools import RunState, ToolInputError, api_name, build_tools

        state = RunState(outputs=dict(outputs))
        tools = {t.card_name: t for t in build_tools(self._card, task, state)}
        notes: list[str] = []
        for call in self._behavior.tool_calls:
            tool = tools.get(call.tool)
            if tool is None:
                notes.append(f"({call.tool} kullanılamadı)")
                continue
            task.set_activity(tool.activity(call.input) or api_name(call.tool))
            try:
                tool.run(call.input)
            except ToolInputError as exc:
                notes.append(f"({call.tool}: {exc})")
        return notes, state.artifacts

    def _simulated_usage(self, task: TaskContext) -> float:
        """Report the configured tokens like a model call would (cost UI without an API key)."""
        tokens = self._behavior.used_tokens
        if tokens <= 0:
            return 0.0
        output = tokens // 5
        usage = TokenUsage((UsageIteration(self._model, tokens - output, output),))
        task.record_llm_call(
            {"model": self._model, "simulated": True, "stop_reason": "end_turn", "tools": []}
            | usage.as_dict()
        )
        return usage.cost_usd


@dataclass(frozen=True)
class RuntimeOptions:
    """Settings every executor may need; built once per worker."""

    prompts_root: Path
    llm_mode: str = "live"  # "fake": claude cards run their `fake` block, no API calls
    model: str = "claude-opus-5-5"
    max_tokens: int = 16_000
    effort: str = "high"
    api_key: str = ""
    llm_client: "LLMClient | None" = None  # tests inject a scripted client


ExecutorFactory = Callable[[AgentCard, RuntimeOptions], Executor]


def _fake_factory(card: AgentCard, options: RuntimeOptions) -> Executor:
    return FakeExecutor(card, model=options.model)


def _claude_factory(card: AgentCard, options: RuntimeOptions) -> Executor:
    if options.llm_mode == "fake" and options.llm_client is None:
        return FakeExecutor(card, model=options.model)
    from app.agents.claude_executor import ClaudeExecutor

    return ClaudeExecutor(card, options)


EXECUTOR_FACTORIES: dict[str, ExecutorFactory] = {
    "fake": _fake_factory,
    "claude": _claude_factory,
}


def build_executor(card: AgentCard, options: RuntimeOptions) -> Executor:
    try:
        factory = EXECUTOR_FACTORIES[card.runtime]
    except KeyError:
        raise NotImplementedError(
            f"'{card.runtime}' çalışma ortamı henüz yok (kart: {card.id})"
        ) from None
    return factory(card, options)
