"""Task board: creation, dependency resolution, atomic claim, leases, retries.

Every method runs in its own short transaction and records an event for every state
change in that same transaction (docs/TASARIM.md §4). Workers never talk to each other;
they only talk to the board.
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.board.errors import InvalidTaskGraphError, NotFoundError, UnknownCapabilityError
from app.board.plan import PlanLimits, plan_problems
from app.events.recorder import EventType, record_event
from app.files.service import StagedArtifact, register_artifact
from app.models import (
    ACTIVE_STATUSES,
    Approval,
    ApprovalDecision,
    Event,
    Project,
    ProjectFileRevision,
    ProjectSection,
    Task,
    TaskStatus,
)
from app.project.service import latest_section, write_section
from app.schemas.project_file import SectionValidationError, validate_section
from app.schemas.task import TaskSpec

BUDGET_EXCEEDED_ERROR = "Token bütçesi aşıldı ({used} / {budget})"
LEASE_EXPIRED_RETRY_ERROR = (
    "Lease süresi doldu (worker yanıt vermedi); görev yeniden kuyruğa alındı"
)
LEASE_EXPIRED_FINAL_ERROR = "Lease süresi doldu ve deneme hakkı bitti ({attempts}/{max_attempts})"


def task_payload(task: Task) -> dict[str, Any]:
    """Task summary carried by `task.*` events: enough to rebuild the board from events."""
    return {
        "id": str(task.id),
        "parent_id": str(task.parent_id) if task.parent_id else None,
        "title": task.title,
        "capability": task.capability,
        "status": task.status.value,
        "priority": task.priority,
        "assigned_agent": task.assigned_agent,
        "worker_id": task.worker_id,
        "attempts": task.attempts,
        "max_attempts": task.max_attempts,
        "depends_on": [str(d) for d in task.depends_on],
        "output_sections": list(task.output_sections),
        "used_tokens": task.used_tokens,
        "budget_tokens": task.budget_tokens,
        "cost_usd": float(task.cost_usd or 0),
        "requires_approval": task.requires_approval,
        "result_summary": task.result_summary,
        "error": task.error,
    }


class Board:
    def __init__(
        self, session_factory: sessionmaker[Session], plan_limits: PlanLimits | None = None
    ) -> None:
        self._sessions = session_factory
        self.plan_limits = plan_limits or PlanLimits()

    @property
    def sessions(self) -> sessionmaker[Session]:
        return self._sessions

    # ------------------------------------------------------------------ projects

    def create_project(self, name: str, customer: str = "") -> Project:
        with self._sessions.begin() as s:
            project = Project(name=name, customer=customer)
            s.add(project)
            s.flush()
            record_event(
                s,
                project_id=project.id,
                type=EventType.PROJECT_CREATED,
                payload={"name": name, "customer": customer},
            )
            s.flush()
            s.refresh(project)
            return project

    def get_project(self, project_id: uuid.UUID) -> Project:
        with self._sessions() as s:
            project = s.get(Project, project_id)
            if project is None:
                raise NotFoundError(f"Proje bulunamadı: {project_id}")
            return project

    def list_projects(self) -> list[Project]:
        with self._sessions() as s:
            return list(s.scalars(select(Project).order_by(Project.created_at.desc())))

    # --------------------------------------------------------------------- tasks

    def create_tasks(
        self,
        project_id: uuid.UUID,
        specs: list[TaskSpec],
        *,
        known_capabilities: Collection[str] | None = None,
    ) -> list[Task]:
        """Put a batch of tasks on the board, validating the dependency graph.

        Tasks with no unfinished dependencies start `ready`, the rest `pending`.
        """
        if not specs:
            return []
        if known_capabilities is not None:
            unknown = sorted({sp.capability for sp in specs} - set(known_capabilities))
            if unknown:
                raise UnknownCapabilityError(
                    f"Hiçbir ajanın sahip olmadığı yetenek(ler): {', '.join(unknown)}"
                )

        with self._sessions.begin() as s:
            if s.get(Project, project_id) is None:
                raise NotFoundError(f"Proje bulunamadı: {project_id}")
            tasks = self._create_tasks(s, project_id, specs)
            for task in tasks:
                s.refresh(task)
            return tasks

    def _create_tasks(
        self,
        s: Session,
        project_id: uuid.UUID,
        specs: Sequence[TaskSpec],
        *,
        agent_id: str | None = None,
    ) -> list[Task]:
        """Insert a validated batch inside the caller's transaction."""
        ids_by_key: dict[str, uuid.UUID] = {}
        for spec in specs:
            if spec.key is not None:
                if spec.key in ids_by_key:
                    raise InvalidTaskGraphError(f"Yinelenen görev anahtarı: {spec.key}")
                ids_by_key[spec.key] = uuid.uuid4()
        new_ids = [ids_by_key[sp.key] if sp.key is not None else uuid.uuid4() for sp in specs]
        new_id_set = set(new_ids)

        resolved_deps: list[list[uuid.UUID]] = []
        external: set[uuid.UUID] = set()
        for spec, task_id in zip(specs, new_ids, strict=True):
            deps: list[uuid.UUID] = []
            for ref in spec.depends_on:
                dep_id = ids_by_key.get(ref) or _parse_uuid(ref)
                if dep_id is None:
                    raise InvalidTaskGraphError(f"'{spec.title}': bilinmeyen bağımlılık {ref!r}")
                if dep_id == task_id:
                    raise InvalidTaskGraphError(f"'{spec.title}' kendisine bağımlı olamaz")
                if dep_id not in new_id_set:
                    external.add(dep_id)
                if dep_id not in deps:
                    deps.append(dep_id)
            resolved_deps.append(deps)

        external_status = self._external_dependency_status(s, project_id, external)
        parents = {sp.parent_id for sp in specs if sp.parent_id is not None}
        self._check_parents(s, project_id, parents)
        _check_acyclic(new_ids, resolved_deps)

        tasks: list[Task] = []
        for spec, task_id, deps in zip(specs, new_ids, resolved_deps, strict=True):
            waiting = [d for d in deps if d in new_id_set or external_status[d] != "done"]
            task = Task(
                id=task_id,
                project_id=project_id,
                parent_id=spec.parent_id,
                title=spec.title,
                capability=spec.capability,
                input=spec.input,
                output_sections=[sec.value for sec in spec.output_sections],
                depends_on=deps,
                status=TaskStatus.pending if waiting else TaskStatus.ready,
                priority=spec.priority,
                max_attempts=spec.max_attempts,
                budget_tokens=spec.budget_tokens,
                requires_approval=spec.requires_approval,
            )
            s.add(task)
            tasks.append(task)
        s.flush()
        for task in tasks:
            record_event(
                s,
                project_id=project_id,
                task_id=task.id,
                agent_id=agent_id,
                type=EventType.TASK_CREATED,
                payload=task_payload(task),
            )
        s.flush()
        return tasks

    def get_task(self, task_id: uuid.UUID) -> Task:
        with self._sessions() as s:
            task = s.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"Görev bulunamadı: {task_id}")
            return task

    def list_tasks(self, project_id: uuid.UUID) -> list[Task]:
        with self._sessions() as s:
            return list(
                s.scalars(select(Task).where(Task.project_id == project_id).order_by(Task.seq))
            )

    def list_events(
        self,
        project_id: uuid.UUID,
        *,
        after_id: int = 0,
        limit: int = 500,
        agent_id: str | None = None,
        latest: bool = False,
    ) -> list[Event]:
        """Events in id order; `latest=True` gives the last `limit` events, not the first."""
        query = select(Event).where(Event.project_id == project_id, Event.id > after_id)
        if agent_id is not None:
            query = query.where(Event.agent_id == agent_id)
        order = Event.id.desc() if latest else Event.id
        with self._sessions() as s:
            events = list(s.scalars(query.order_by(order).limit(limit)))
        return sorted(events, key=lambda e: e.id) if latest else events

    # ------------------------------------------------------------ worker protocol

    def claim(
        self,
        *,
        agent_id: str,
        capabilities: Collection[str],
        worker_id: str,
        lease_seconds: float,
    ) -> Task | None:
        """Atomically take the next ready task matching `capabilities`, or None."""
        with self._sessions.begin() as s:
            task = s.scalars(
                select(Task)
                .where(Task.status == TaskStatus.ready, Task.capability.in_(list(capabilities)))
                .order_by(Task.priority.desc(), Task.seq)
                .with_for_update(skip_locked=True)
                .limit(1)
            ).first()
            if task is None:
                return None
            task.assigned_agent = agent_id
            task.worker_id = worker_id
            task.attempts += 1
            task.lease_expires_at = func.now() + timedelta(seconds=lease_seconds)
            self._transition(s, task, TaskStatus.claimed, agent_id=agent_id)
            s.flush()
            s.refresh(task)
            return task

    def start(self, task_id: uuid.UUID, worker_id: str) -> bool:
        """claimed -> running. False if this worker no longer owns the task."""
        with self._sessions.begin() as s:
            task = self._owned(s, task_id, worker_id, (TaskStatus.claimed,))
            if task is None:
                return False
            task.started_at = func.clock_timestamp()
            self._transition(s, task, TaskStatus.running, agent_id=task.assigned_agent)
            return True

    def heartbeat(self, task_id: uuid.UUID, worker_id: str, lease_seconds: float) -> bool:
        """Extend the lease. False means the lease was lost: the worker must stop."""
        with self._sessions.begin() as s:
            task = self._owned(s, task_id, worker_id, ACTIVE_STATUSES)
            if task is None:
                return False
            task.lease_expires_at = func.now() + timedelta(seconds=lease_seconds)
            return True

    def complete(
        self,
        task_id: uuid.UUID,
        worker_id: str,
        *,
        result_summary: str,
        outputs: Mapping[ProjectSection, Any] | None = None,
        used_tokens: int = 0,
        cost_usd: float = 0.0,
        new_tasks: Sequence[TaskSpec] = (),
        known_capabilities: Collection[str] | None = None,
        artifacts: Sequence[StagedArtifact] = (),
    ) -> TaskStatus | None:
        """Finish a task: write its outputs, add its child tasks, release dependents.

        Returns the new status, or None if the worker no longer owns the task (its
        result is discarded). Exceeding the token budget, writing a section the task
        did not declare, invalid section data or an invalid plan fail the task; nothing
        of a failed result is written.
        """
        outputs = outputs or {}
        with self._sessions.begin() as s:
            task = self._owned(s, task_id, worker_id, ACTIVE_STATUSES)
            if task is None:
                return None
            agent_id = task.assigned_agent
            self._charge(task, used_tokens, cost_usd)
            task.lease_expires_at = None

            try:
                validated = self._check_result(s, task, outputs, new_tasks, known_capabilities)
            except _ResultRejectedError as exc:
                self._finish(s, task, TaskStatus.failed, error=str(exc))
                return task.status

            for section, data in validated.items():
                write_section(
                    s,
                    project_id=task.project_id,
                    section=section,
                    data=data,
                    task_id=task.id,
                    agent_id=agent_id,
                )
            for staged in artifacts:
                register_artifact(
                    s,
                    project_id=task.project_id,
                    task_id=task.id,
                    agent_id=agent_id,
                    staged=staged,
                )
            if new_tasks:
                children = [sp.model_copy(update={"parent_id": task.id}) for sp in new_tasks]
                self._create_tasks(s, task.project_id, children, agent_id=agent_id)
            task.result_summary = result_summary
            task.error = None

            if task.requires_approval:
                approval = Approval(
                    task_id=task.id,
                    question=f"“{task.title}” sonucunu onaylıyor musunuz?",
                    options=[d.value for d in ApprovalDecision],
                )
                s.add(approval)
                s.flush()
                self._transition(s, task, TaskStatus.waiting_approval, agent_id=agent_id)
                record_event(
                    s,
                    project_id=task.project_id,
                    task_id=task.id,
                    agent_id=agent_id,
                    type=EventType.APPROVAL_REQUESTED,
                    payload={"approval_id": str(approval.id), "question": approval.question},
                )
            else:
                self._finish(s, task, TaskStatus.done)
            return task.status

    def fail(
        self,
        task_id: uuid.UUID,
        worker_id: str,
        *,
        error: str,
        used_tokens: int = 0,
        cost_usd: float = 0.0,
        retryable: bool = True,
    ) -> TaskStatus | None:
        """Report a failed run. Retries (back to `ready`) while attempts remain."""
        with self._sessions.begin() as s:
            task = self._owned(s, task_id, worker_id, ACTIVE_STATUSES)
            if task is None:
                return None
            self._charge(task, used_tokens, cost_usd)
            task.lease_expires_at = None
            if task.used_tokens > task.budget_tokens:
                error = BUDGET_EXCEEDED_ERROR.format(
                    used=task.used_tokens, budget=task.budget_tokens
                )
                retryable = False
            if retryable and task.attempts < task.max_attempts:
                task.worker_id = None
                task.error = error
                self._transition(s, task, TaskStatus.ready, agent_id=task.assigned_agent)
            else:
                self._finish(s, task, TaskStatus.failed, error=error)
            return task.status

    def reclaim_expired(self) -> list[uuid.UUID]:
        """Return tasks whose lease ran out to `ready` (or `failed` when out of attempts)."""
        with self._sessions.begin() as s:
            expired = list(
                s.scalars(
                    select(Task)
                    .where(Task.status.in_(ACTIVE_STATUSES), Task.lease_expires_at < func.now())
                    .with_for_update(skip_locked=True)
                )
            )
            for task in expired:
                task.lease_expires_at = None
                if task.attempts >= task.max_attempts:
                    self._finish(
                        s,
                        task,
                        TaskStatus.failed,
                        error=LEASE_EXPIRED_FINAL_ERROR.format(
                            attempts=task.attempts, max_attempts=task.max_attempts
                        ),
                    )
                else:
                    task.worker_id = None
                    task.error = LEASE_EXPIRED_RETRY_ERROR
                    self._transition(s, task, TaskStatus.ready, reason="lease_expired")
            return [t.id for t in expired]

    # ----------------------------------------------------------------- approvals

    def resolve_approval(
        self,
        approval_id: uuid.UUID,
        decision: ApprovalDecision,
        *,
        decided_by: str,
        comment: str | None = None,
    ) -> Approval:
        with self._sessions.begin() as s:
            approval = s.get(Approval, approval_id, with_for_update=True)
            if approval is None:
                raise NotFoundError(f"Onay bulunamadı: {approval_id}")
            if approval.decision is not None:
                raise InvalidTaskGraphError("Bu onay zaten karara bağlanmış")
            task = s.get(Task, approval.task_id, with_for_update=True)
            assert task is not None  # FK guarantees it
            approval.decision = decision
            approval.decided_by = decided_by
            approval.comment = comment
            approval.decided_at = func.now()
            record_event(
                s,
                project_id=task.project_id,
                task_id=task.id,
                type=EventType.APPROVAL_RESOLVED,
                payload={
                    "approval_id": str(approval.id),
                    "decision": decision.value,
                    "decided_by": decided_by,
                    "comment": comment,
                },
            )
            if decision is ApprovalDecision.approved:
                self._finish(s, task, TaskStatus.done)
            else:
                self._finish(s, task, TaskStatus.failed, error=f"Onay reddedildi: {comment or '-'}")
            s.flush()
            s.refresh(approval)
            return approval

    # ---------------------------------------------------------------- agent status

    def record_agent_status(
        self,
        *,
        project_id: uuid.UUID,
        agent_id: str,
        status: str,
        task_id: uuid.UUID | None = None,
        activity: str | None = None,
    ) -> None:
        with self._sessions.begin() as s:
            record_event(
                s,
                project_id=project_id,
                task_id=task_id,
                agent_id=agent_id,
                type=EventType.AGENT_STATUS,
                payload={
                    "agent_id": agent_id,
                    "status": status,
                    "task_id": str(task_id) if task_id else None,
                    "activity": activity,
                },
            )

    def record_agent_speech(
        self,
        *,
        project_id: uuid.UUID,
        agent_id: str,
        text: str,
        task_id: uuid.UUID | None = None,
    ) -> None:
        """A short "what I'm doing" sentence, shown as a speech bubble in the office."""
        with self._sessions.begin() as s:
            record_event(
                s,
                project_id=project_id,
                task_id=task_id,
                agent_id=agent_id,
                type=EventType.AGENT_SPEECH,
                payload={"agent_id": agent_id, "text": text[:280]},
            )

    # ------------------------------------------------------------- project file

    def read_section(
        self, project_id: uuid.UUID, section: ProjectSection
    ) -> tuple[int, Any] | None:
        """Latest (revision, data) of a Project File section, or None if never written."""
        with self._sessions() as s:
            revision = latest_section(s, project_id=project_id, section=section)
            return None if revision is None else (revision.revision, revision.data)

    def project_file(self, project_id: uuid.UUID) -> list[ProjectFileRevision]:
        """Latest revision of every section that has been written."""
        with self._sessions() as s:
            rows = s.scalars(
                select(ProjectFileRevision)
                .where(ProjectFileRevision.project_id == project_id)
                .order_by(ProjectFileRevision.section, ProjectFileRevision.revision.desc())
            )
            latest: dict[ProjectSection, ProjectFileRevision] = {}
            for row in rows:
                latest.setdefault(row.section, row)
            return list(latest.values())

    def section_history(
        self, project_id: uuid.UUID, section: ProjectSection
    ) -> list[ProjectFileRevision]:
        with self._sessions() as s:
            return list(
                s.scalars(
                    select(ProjectFileRevision)
                    .where(
                        ProjectFileRevision.project_id == project_id,
                        ProjectFileRevision.section == section,
                    )
                    .order_by(ProjectFileRevision.revision.desc())
                )
            )

    def answer_open_question(
        self, project_id: uuid.UUID, question_id: str, answer: str, *, answered_by: str
    ) -> ProjectFileRevision:
        """A person answers an open question: a new `open_questions` revision."""
        with self._sessions.begin() as s:
            current = latest_section(
                s, project_id=project_id, section=ProjectSection.open_questions
            )
            data = dict(current.data) if current is not None else {"items": []}
            items = [dict(i) for i in data.get("items", [])]
            for item in items:
                if item.get("id") == question_id:
                    item["answer"] = answer
                    item["answered_by"] = answered_by
                    break
            else:
                raise NotFoundError(f"Açık soru bulunamadı: {question_id}")
            data["items"] = items
            revision = write_section(
                s,
                project_id=project_id,
                section=ProjectSection.open_questions,
                data=data,
                agent_id=None,
                written_by=answered_by,
            )
            s.flush()
            s.refresh(revision)
            return revision

    # ------------------------------------------------------------------- llm usage

    def record_llm_call(
        self,
        *,
        project_id: uuid.UUID,
        task_id: uuid.UUID,
        agent_id: str,
        usage: Mapping[str, Any],
    ) -> None:
        """Audit one model call (model, tokens, cost, tools) as an `llm.call` event."""
        with self._sessions.begin() as s:
            record_event(
                s,
                project_id=project_id,
                task_id=task_id,
                agent_id=agent_id,
                type=EventType.LLM_CALL,
                payload={"agent_id": agent_id, **usage},
            )

    # ------------------------------------------------------------------ internals

    @staticmethod
    def _charge(task: Task, used_tokens: int, cost_usd: float) -> None:
        task.used_tokens += used_tokens
        task.cost_usd = (task.cost_usd or Decimal(0)) + Decimal(str(round(cost_usd, 6)))

    def _check_result(
        self,
        s: Session,
        task: Task,
        outputs: Mapping[ProjectSection, Any],
        new_tasks: Sequence[TaskSpec],
        known_capabilities: Collection[str] | None,
    ) -> dict[ProjectSection, Any]:
        """Validate a finished run; returns normalised outputs or raises _ResultRejectedError."""
        if task.used_tokens > task.budget_tokens:
            raise _ResultRejectedError(
                BUDGET_EXCEEDED_ERROR.format(used=task.used_tokens, budget=task.budget_tokens)
            )
        undeclared = sorted(sec.value for sec in outputs if sec.value not in task.output_sections)
        if undeclared:
            raise _ResultRejectedError(
                f"Görevin yazma izni olmayan bölüm(ler): {', '.join(undeclared)}"
            )
        validated: dict[ProjectSection, Any] = {}
        for section, data in outputs.items():
            try:
                validated[section] = validate_section(section, data)
            except SectionValidationError as exc:
                raise _ResultRejectedError(str(exc)) from exc
        if new_tasks:
            self._check_plan(s, task, new_tasks, known_capabilities)
        return validated

    def _check_plan(
        self,
        s: Session,
        task: Task,
        new_tasks: Sequence[TaskSpec],
        known_capabilities: Collection[str] | None,
    ) -> None:
        limits = self.plan_limits
        caps = (
            known_capabilities
            if known_capabilities is not None
            else {sp.capability for sp in new_tasks}
        )
        problems = plan_problems(list(new_tasks), known_capabilities=caps, limits=limits)
        depth = self._depth(s, task) + 1
        if depth > limits.max_task_depth:
            problems.append(
                f"Görev ağacı çok derin: alt görevler {depth}. seviyede olur "
                f"(en fazla {limits.max_task_depth})"
            )
        existing = s.scalar(
            select(func.count()).select_from(Task).where(Task.project_id == task.project_id)
        )
        if (existing or 0) + len(new_tasks) > limits.max_tasks_per_project:
            problems.append(
                f"Projedeki görev sayısı sınırı aşılır: {existing} + {len(new_tasks)} "
                f"(en fazla {limits.max_tasks_per_project})"
            )
        if problems:
            raise _ResultRejectedError("Plan reddedildi: " + "; ".join(problems))

    @staticmethod
    def _depth(s: Session, task: Task) -> int:
        """1 for a root task, 2 for its children, ..."""
        depth = 1
        parent_id = task.parent_id
        while parent_id is not None and depth <= 64:
            depth += 1
            parent_id = s.scalar(select(Task.parent_id).where(Task.id == parent_id))
        return depth

    @staticmethod
    def _owned(
        s: Session,
        task_id: uuid.UUID,
        worker_id: str,
        statuses: Collection[TaskStatus],
    ) -> Task | None:
        task = s.get(Task, task_id, with_for_update=True)
        if task is None or task.worker_id != worker_id or task.status not in statuses:
            return None
        return task

    @staticmethod
    def _transition(
        s: Session,
        task: Task,
        new_status: TaskStatus,
        *,
        agent_id: str | None = None,
        reason: str | None = None,
    ) -> None:
        old_status = task.status
        task.status = new_status
        payload = task_payload(task)
        payload["from_status"] = old_status.value
        if reason:
            payload["reason"] = reason
        record_event(
            s,
            project_id=task.project_id,
            task_id=task.id,
            agent_id=agent_id,
            type=EventType.TASK_UPDATED,
            payload=payload,
        )

    def _finish(
        self, s: Session, task: Task, status: TaskStatus, *, error: str | None = None
    ) -> None:
        task.finished_at = func.clock_timestamp()
        task.lease_expires_at = None
        if error is not None:
            task.error = error
        self._transition(s, task, status, agent_id=task.assigned_agent)
        if status is TaskStatus.done:
            self._release_dependents(s, task)

    def _release_dependents(self, s: Session, finished: Task) -> None:
        s.flush()
        dependents = s.scalars(
            select(Task)
            .where(Task.status == TaskStatus.pending, Task.depends_on.contains([finished.id]))
            .order_by(Task.seq)
            .with_for_update()
        )
        for dependent in dependents:
            unfinished = s.scalar(
                select(func.count())
                .select_from(Task)
                .where(Task.id.in_(dependent.depends_on), Task.status != TaskStatus.done)
            )
            if unfinished == 0:
                self._transition(s, dependent, TaskStatus.ready)

    @staticmethod
    def _external_dependency_status(
        s: Session, project_id: uuid.UUID, ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, str]:
        if not ids:
            return {}
        rows = s.execute(
            select(Task.id, Task.status).where(Task.id.in_(ids), Task.project_id == project_id)
        ).all()
        found = {row.id: row.status.value for row in rows}
        missing = ids - found.keys()
        if missing:
            raise InvalidTaskGraphError(
                "Bu projede olmayan bağımlılık(lar): " + ", ".join(sorted(map(str, missing)))
            )
        failed = [str(i) for i, st in found.items() if st == TaskStatus.failed.value]
        if failed:
            raise InvalidTaskGraphError(
                "Başarısız görev(ler)e bağımlılık eklenemez: " + ", ".join(sorted(failed))
            )
        return found

    @staticmethod
    def _check_parents(s: Session, project_id: uuid.UUID, parent_ids: set[uuid.UUID]) -> None:
        if not parent_ids:
            return
        found = set(
            s.scalars(select(Task.id).where(Task.id.in_(parent_ids), Task.project_id == project_id))
        )
        missing = parent_ids - found
        if missing:
            raise InvalidTaskGraphError(
                "Bu projede olmayan üst görev(ler): " + ", ".join(sorted(map(str, missing)))
            )


class _ResultRejectedError(Exception):
    """A run's result cannot be accepted; the task fails with this message."""


def _parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _check_acyclic(ids: list[uuid.UUID], deps: list[list[uuid.UUID]]) -> None:
    """Kahn's algorithm over the new tasks (existing tasks cannot depend on new ones)."""
    batch = set(ids)
    indegree = {i: sum(1 for d in ds if d in batch) for i, ds in zip(ids, deps, strict=True)}
    dependents: dict[uuid.UUID, list[uuid.UUID]] = {i: [] for i in ids}
    for i, ds in zip(ids, deps, strict=True):
        for d in ds:
            if d in batch:
                dependents[d].append(i)
    queue = [i for i, n in indegree.items() if n == 0]
    seen = 0
    while queue:
        node = queue.pop()
        seen += 1
        for nxt in dependents[node]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if seen != len(ids):
        raise InvalidTaskGraphError("Görev bağımlılıklarında döngü var")
