import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.agents.cards import AgentRegistry
from app.api.deps import get_board, get_registry
from app.board.errors import UnknownCapabilityError
from app.board.service import Board
from app.config import get_settings
from app.models import ProjectSection
from app.schemas.event import EventRead
from app.schemas.project import ProjectCreate, ProjectRead
from app.schemas.prompt import PromptCreate
from app.schemas.task import TaskRead, TaskSpec

router = APIRouter(prefix="/api/projects", tags=["projects"])

BoardDep = Annotated[Board, Depends(get_board)]
RegistryDep = Annotated[AgentRegistry, Depends(get_registry)]


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, board: BoardDep) -> ProjectRead:
    return ProjectRead.model_validate(board.create_project(body.name, body.customer))


@router.get("", response_model=list[ProjectRead])
def list_projects(board: BoardDep) -> list[ProjectRead]:
    return [ProjectRead.model_validate(p) for p in board.list_projects()]


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: uuid.UUID, board: BoardDep) -> ProjectRead:
    return ProjectRead.model_validate(board.get_project(project_id))


@router.get("/{project_id}/tasks", response_model=list[TaskRead])
def list_tasks(project_id: uuid.UUID, board: BoardDep) -> list[TaskRead]:
    board.get_project(project_id)  # 404 for unknown projects
    return [TaskRead.model_validate(t) for t in board.list_tasks(project_id)]


@router.post(
    "/{project_id}/tasks", response_model=list[TaskRead], status_code=status.HTTP_201_CREATED
)
def create_tasks(
    project_id: uuid.UUID, specs: list[TaskSpec], board: BoardDep, registry: RegistryDep
) -> list[TaskRead]:
    """Create one or more tasks; `key`/`depends_on` express dependencies inside the batch."""
    tasks = board.create_tasks(project_id, specs, known_capabilities=registry.capabilities())
    return [TaskRead.model_validate(t) for t in tasks]


@router.post(
    "/{project_id}/prompt", response_model=list[TaskRead], status_code=status.HTTP_201_CREATED
)
def submit_prompt(
    project_id: uuid.UUID,
    body: PromptCreate,
    request: Request,
    board: BoardDep,
    registry: RegistryDep,
) -> list[TaskRead]:
    """The prompt bar: one planning task; whoever can plan (Proje Müdürü) breaks it down.

    The planner's result is a task tree added under this task (docs/TASARIM.md §4.3).
    """
    capability = get_settings().prompt_capability
    if not registry.agents_for(capability):
        raise UnknownCapabilityError(f"İşi planlayacak ajan yok (yetenek: {capability})")
    spec = TaskSpec(
        title="Talebi incele ve işi planla",
        capability=capability,
        input={
            "prompt": body.text,
            # Default: every file uploaded to the project so far.
            "uploads": body.uploads
            or sorted({u.filename for u in request.app.state.files.list_uploads(project_id)}),
            "expects_plan": True,
            "optional_sections": [ProjectSection.open_questions.value],
        },
        output_sections=[ProjectSection.open_questions],
        priority=10,
    )
    tasks = board.create_tasks(project_id, [spec], known_capabilities=registry.capabilities())
    return [TaskRead.model_validate(t) for t in tasks]


@router.get("/{project_id}/events", response_model=list[EventRead])
def list_events(
    project_id: uuid.UUID,
    board: BoardDep,
    after_id: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    agent_id: str | None = None,
    latest: bool = False,
) -> list[EventRead]:
    """Event log. `latest=true` gives the last `limit` events (still in id order)."""
    board.get_project(project_id)
    events = board.list_events(
        project_id, after_id=after_id, limit=limit, agent_id=agent_id, latest=latest
    )
    return [EventRead.model_validate(e) for e in events]
