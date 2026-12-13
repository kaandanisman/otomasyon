"""Checks for task plans proposed by agents (Proje Müdürü), before they reach the board.

The same checks run twice: inside the agent's `propose_plan` tool, so the model gets a
precise error and can fix its plan, and again in `Board.complete` as the final guard.
"""

from collections.abc import Collection
from dataclasses import dataclass

from app.schemas.task import TaskSpec


@dataclass(frozen=True)
class PlanLimits:
    max_tasks_per_plan: int = 25
    max_tasks_per_project: int = 200
    max_task_depth: int = 3


def plan_problems(
    specs: list[TaskSpec],
    *,
    known_capabilities: Collection[str],
    limits: PlanLimits,
) -> list[str]:
    """Everything wrong with a plan, as Turkish sentences an LLM (or a person) can act on.

    Only checks that need no database: size, capabilities, keys and the dependency graph
    inside the plan. Dependencies must be keys of the same plan.
    """
    problems: list[str] = []
    if not specs:
        problems.append("Plan boş: en az bir görev olmalı")
    if len(specs) > limits.max_tasks_per_plan:
        problems.append(
            f"Plan çok büyük: {len(specs)} görev (en fazla {limits.max_tasks_per_plan})"
        )

    known = set(known_capabilities)
    unknown = sorted({sp.capability for sp in specs} - known)
    if unknown:
        problems.append(
            "Hiçbir ajanın sahip olmadığı yetenek(ler): "
            + ", ".join(unknown)
            + ". Geçerli yetenekler: "
            + ", ".join(sorted(known))
        )

    keys: dict[str, int] = {}
    for index, spec in enumerate(specs):
        if spec.key is None:
            problems.append(f"{index + 1}. görevin ('{spec.title}') anahtarı (key) yok")
        elif spec.key in keys:
            problems.append(f"Yinelenen görev anahtarı: {spec.key}")
        else:
            keys[spec.key] = index

    for spec in specs:
        for ref in spec.depends_on:
            if ref not in keys:
                problems.append(f"'{spec.title}': planda olmayan bağımlılık {ref!r}")
            elif ref == spec.key:
                problems.append(f"'{spec.title}' kendisine bağımlı olamaz")

    if not problems and _has_cycle(specs):
        problems.append("Görev bağımlılıklarında döngü var")
    return problems


def _has_cycle(specs: list[TaskSpec]) -> bool:
    deps = {sp.key: [d for d in sp.depends_on] for sp in specs}
    state: dict[str | None, int] = {}  # 1 = visiting, 2 = done

    def visit(key: str | None) -> bool:
        if state.get(key) == 1:
            return True
        if state.get(key) == 2:
            return False
        state[key] = 1
        if any(visit(d) for d in deps.get(key, [])):
            return True
        state[key] = 2
        return False

    return any(visit(sp.key) for sp in specs)
