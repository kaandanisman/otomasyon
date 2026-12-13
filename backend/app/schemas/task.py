import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models import ProjectSection, TaskStatus
from app.schemas.common import Capability


class TaskSpec(BaseModel):
    """A task to put on the board.

    `key` is a caller-chosen local name so tasks created in one batch can depend on each
    other; `depends_on` entries are either such keys or ids of tasks already on the board.
    """

    model_config = ConfigDict(extra="forbid")

    key: str | None = None
    title: str = Field(min_length=1)
    capability: Capability
    input: dict[str, Any] = Field(default_factory=dict)
    output_sections: list[ProjectSection] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    parent_id: uuid.UUID | None = None
    priority: int = 0
    max_attempts: int = Field(default=3, ge=1, le=10)
    budget_tokens: int = Field(default=200_000, ge=0)
    requires_approval: bool = False


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    parent_id: uuid.UUID | None
    title: str
    capability: str
    input: dict[str, Any]
    output_sections: list[str]
    depends_on: list[uuid.UUID]
    status: TaskStatus
    priority: int
    assigned_agent: str | None
    worker_id: str | None
    lease_expires_at: datetime | None
    attempts: int
    max_attempts: int
    budget_tokens: int
    used_tokens: int
    result_summary: str | None
    error: str | None
    requires_approval: bool
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
