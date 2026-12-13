"""Executors run one task for one agent. The card's `runtime` picks the executor.

Sprint 1 has only the fake executor; Sprint 3 adds `claude` (Claude Agent SDK).
New runtimes register here; agents themselves are never special-cased.
"""

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.agents.cards import AgentCard
from app.models import ProjectSection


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
    say: Callable[[str], None] = lambda text: None


@dataclass
class ExecutionResult:
    result_summary: str
    outputs: dict[ProjectSection, Any] = field(default_factory=dict)
    used_tokens: int = 0


class TaskCancelledError(Exception):
    pass


class ExecutorError(Exception):
    """A run failed. `retryable=False` fails the task immediately."""

    def __init__(self, message: str, *, retryable: bool = True, used_tokens: int = 0) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.used_tokens = used_tokens


class Executor(Protocol):
    def run(self, task: TaskContext) -> ExecutionResult: ...


class FakeExecutor:
    """Waits `duration_seconds`, then writes a fixed result for each output section."""

    def __init__(self, card: AgentCard) -> None:
        assert card.fake is not None
        self._card = card
        self._behavior = card.fake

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
                "fake": True,
                "agent": self._card.id,
                "task_id": str(task.task_id),
                "task_title": task.title,
                **self._behavior.outputs.get(section, {}),
            }
        return ExecutionResult(
            result_summary=self._behavior.result_summary,
            outputs=outputs,
            used_tokens=self._behavior.used_tokens,
        )


ExecutorFactory = Callable[[AgentCard], Executor]

EXECUTOR_FACTORIES: dict[str, ExecutorFactory] = {
    "fake": FakeExecutor,
}


def build_executor(card: AgentCard) -> Executor:
    try:
        factory = EXECUTOR_FACTORIES[card.runtime]
    except KeyError:
        raise NotImplementedError(
            f"'{card.runtime}' çalışma ortamı henüz yok (kart: {card.id})"
        ) from None
    return factory(card)
