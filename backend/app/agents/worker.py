"""Worker process: one agent card, one loop.

The loop: give back expired leases -> claim a matching ready task -> run it while
heart-beating the lease -> report the result to the board. Workers only ever talk to
the board, never to each other.

    uv run python -m app.agents.worker --card proje-okuyucu
"""

import argparse
import logging
import os
import signal
import socket
import threading
import uuid
from pathlib import Path
from types import FrameType
from typing import Any

from app.agents.cards import AgentCard, AgentRegistry, load_registry
from app.agents.executors import (
    ExecutionResult,
    Executor,
    ExecutorError,
    RuntimeOptions,
    TaskCancelledError,
    TaskContext,
    build_executor,
)
from app.board.plan import PlanLimits
from app.board.service import Board
from app.config import Settings, get_settings
from app.db import get_sessionmaker
from app.files.service import FileStore, absolute
from app.models import ProjectSection, Task, TaskStatus
from mcp_servers.pricing_db import lookup as lookup_prices

log = logging.getLogger("app.worker")


class AgentStatus:
    IDLE = "idle"
    WORKING = "working"
    ERROR = "error"


def runtime_options(settings: Settings, cards_dir: Path | None = None) -> RuntimeOptions:
    return RuntimeOptions(
        prompts_root=(cards_dir or settings.cards_dir).parent,
        llm_mode=settings.llm_mode,
        model=settings.default_model,
        max_tokens=settings.llm_max_tokens,
        effort=settings.llm_effort,
        api_key=settings.anthropic_api_key,
    )


def plan_limits(settings: Settings) -> PlanLimits:
    return PlanLimits(
        max_tasks_per_plan=settings.max_tasks_per_plan,
        max_tasks_per_project=settings.max_tasks_per_project,
        max_task_depth=settings.max_task_depth,
    )


def default_worker_id(agent_id: str) -> str:
    return f"{agent_id}@{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


class Worker:
    def __init__(
        self,
        card: AgentCard,
        board: Board,
        *,
        worker_id: str | None = None,
        lease_seconds: float | None = None,
        poll_interval: float | None = None,
        executor: Executor | None = None,
        registry: AgentRegistry | None = None,
        options: RuntimeOptions | None = None,
    ) -> None:
        settings = get_settings()
        self.card = card
        self.board = board
        self.worker_id = worker_id or default_worker_id(card.id)
        self.lease_seconds = lease_seconds or settings.lease_seconds
        self.poll_interval = poll_interval or settings.poll_interval_seconds
        self.executor = executor or build_executor(card, options or runtime_options(settings))
        # The office's capabilities: plans may only use these (None: not checked).
        self.known_capabilities = frozenset(registry.capabilities()) if registry else None
        self.approval_capabilities = frozenset(
            cap for c in (registry.all() if registry else [card]) for cap in c.approval_required_for
        )
        self.stop_event = threading.Event()
        self.files = FileStore(board.sessions)

    # ---------------------------------------------------------------- main loop

    def run(self, max_tasks: int | None = None) -> int:
        """Process tasks until `stop_event` is set (or `max_tasks` reached)."""
        done = 0
        log.info("worker %s started (capabilities: %s)", self.worker_id, self.card.capabilities)
        while not self.stop_event.is_set():
            try:
                worked = self.run_once()
            except Exception:
                log.exception("worker %s: board error, retrying", self.worker_id)
                worked = False
            if worked:
                done += 1
                if max_tasks is not None and done >= max_tasks:
                    break
            else:
                self.stop_event.wait(self.poll_interval)
        log.info("worker %s stopped after %d task(s)", self.worker_id, done)
        return done

    def run_once(self) -> bool:
        """Claim and run at most one task. Returns True if a task was processed."""
        self.board.reclaim_expired()
        task = self.board.claim(
            agent_id=self.card.id,
            capabilities=self.card.capabilities,
            worker_id=self.worker_id,
            lease_seconds=self.lease_seconds,
        )
        if task is None:
            return False
        self._execute(task)
        return True

    # ---------------------------------------------------------------- execution

    def _execute(self, task: Task) -> None:
        if not self.board.start(task.id, self.worker_id):
            return
        log.info("worker %s running task %s (%s)", self.worker_id, task.id, task.title)
        self.board.record_agent_status(
            project_id=task.project_id,
            agent_id=self.card.id,
            status=AgentStatus.WORKING,
            task_id=task.id,
            activity=task.title,
        )

        cancelled = threading.Event()
        lease_lost = threading.Event()
        finished = threading.Event()
        heartbeat = threading.Thread(
            target=self._heartbeat_loop,
            args=(task, cancelled, lease_lost, finished),
            name=f"heartbeat-{task.id}",
            daemon=True,
        )
        heartbeat.start()

        context = TaskContext(
            task_id=task.id,
            project_id=task.project_id,
            title=task.title,
            capability=task.capability,
            input=task.input,
            output_sections=[ProjectSection(s) for s in task.output_sections],
            attempt=task.attempts,
            cancelled=cancelled,
            say=lambda text: self.board.record_agent_speech(
                project_id=task.project_id, agent_id=self.card.id, text=text, task_id=task.id
            ),
            set_activity=lambda text: self.board.record_agent_status(
                project_id=task.project_id,
                agent_id=self.card.id,
                status=AgentStatus.WORKING,
                task_id=task.id,
                activity=text,
            ),
            read_section=lambda section: self.board.read_section(task.project_id, section),
            record_llm_call=lambda usage: self.board.record_llm_call(
                project_id=task.project_id, task_id=task.id, agent_id=self.card.id, usage=usage
            ),
            budget_tokens=task.budget_tokens,
            used_tokens=task.used_tokens,
            known_capabilities=self.known_capabilities or frozenset(),
            approval_capabilities=self.approval_capabilities,
            plan_limits=self.board.plan_limits,
            list_uploads=lambda: [u.filename for u in self.files.list_uploads(task.project_id)],
            upload_path=lambda name: absolute(self.files.find_upload(task.project_id, name).path),
            lookup_prices=self._lookup_prices,
        )
        final_status = AgentStatus.IDLE
        try:
            result: ExecutionResult = self.executor.run(context)
        except TaskCancelledError:
            if not lease_lost.is_set():
                self.board.fail(task.id, self.worker_id, error="Worker durduruldu")
        except ExecutorError as exc:
            final_status = AgentStatus.ERROR
            self.board.fail(
                task.id,
                self.worker_id,
                error=str(exc),
                used_tokens=exc.used_tokens,
                cost_usd=exc.cost_usd,
                retryable=exc.retryable,
            )
        except Exception as exc:
            final_status = AgentStatus.ERROR
            log.exception("worker %s: task %s crashed", self.worker_id, task.id)
            self.board.fail(task.id, self.worker_id, error=f"Beklenmeyen hata: {exc!r}")
        else:
            status = self.board.complete(
                task.id,
                self.worker_id,
                result_summary=result.result_summary,
                outputs=result.outputs,
                used_tokens=result.used_tokens,
                cost_usd=result.cost_usd,
                new_tasks=result.new_tasks,
                artifacts=result.artifacts,
                known_capabilities=self.known_capabilities,
            )
            if status is TaskStatus.failed:
                final_status = AgentStatus.ERROR
            if status is None:
                log.warning(
                    "worker %s: lease lost, result of %s discarded", self.worker_id, task.id
                )
        finally:
            finished.set()
            heartbeat.join()
            self.board.record_agent_status(
                project_id=task.project_id,
                agent_id=self.card.id,
                status=final_status,
                task_id=task.id,
            )

    def _lookup_prices(self, order_numbers: list[str]) -> list[dict[str, Any]]:
        with self.board.sessions() as s:
            return lookup_prices(s, order_numbers)

    def _heartbeat_loop(
        self,
        task: Task,
        cancelled: threading.Event,
        lease_lost: threading.Event,
        finished: threading.Event,
    ) -> None:
        interval = max(self.lease_seconds / 3, 0.05)
        while not finished.wait(interval):
            if self.stop_event.is_set():
                cancelled.set()
            try:
                alive = self.board.heartbeat(task.id, self.worker_id, self.lease_seconds)
            except Exception:
                log.exception("worker %s: heartbeat failed", self.worker_id)
                continue
            if not alive:
                log.warning("worker %s: lease lost for task %s", self.worker_id, task.id)
                lease_lost.set()
                cancelled.set()
                return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bir ajan kartı için worker çalıştırır")
    parser.add_argument("--card", required=True, help="ajan kart id'si")
    parser.add_argument("--cards-dir", default=None)
    parser.add_argument("--worker-id", default=None)
    parser.add_argument("--lease-seconds", type=float, default=None)
    parser.add_argument("--poll-interval", type=float, default=None)
    parser.add_argument("--max-tasks", type=int, default=None)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = get_settings()
    cards_dir = Path(args.cards_dir) if args.cards_dir else settings.cards_dir
    registry = load_registry(cards_dir)
    card = registry.get(args.card)
    worker = Worker(
        card,
        Board(get_sessionmaker(), plan_limits(settings)),
        worker_id=args.worker_id,
        lease_seconds=args.lease_seconds,
        poll_interval=args.poll_interval,
        registry=registry,
        options=runtime_options(settings, cards_dir),
    )

    def _stop(signum: int, frame: FrameType | None) -> None:
        worker.stop_event.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    worker.run(max_tasks=args.max_tasks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
