import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class UploadRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    filename: str
    size: int
    content_type: str
    sha256: str
    created_at: datetime


class ArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    task_id: uuid.UUID | None
    agent_id: str | None
    kind: str
    filename: str
    size: int
    created_at: datetime


class SectionRevisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    section: str
    revision: int
    written_by_task: uuid.UUID | None
    written_by_agent: str | None
    data: Any
    created_at: datetime


class AnswerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=5000)
    answered_by: str = Field(default="kullanıcı", min_length=1, max_length=100)
