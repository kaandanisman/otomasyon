"""Writes events to the append-only `events` table.

Events are recorded in the same transaction as the state change they describe, so the
log never disagrees with the data. (Sprint 2 adds Redis fan-out after commit.)
"""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import Event


class EventType:
    PROJECT_CREATED = "project.created"
    TASK_CREATED = "task.created"
    TASK_UPDATED = "task.updated"
    AGENT_STATUS = "agent.status"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_RESOLVED = "approval.resolved"
    PROJECT_FILE_UPDATED = "project_file.updated"


def record_event(
    session: Session,
    *,
    project_id: uuid.UUID,
    type: str,
    payload: dict[str, Any] | None = None,
    task_id: uuid.UUID | None = None,
    agent_id: str | None = None,
) -> Event:
    event = Event(
        project_id=project_id,
        task_id=task_id,
        agent_id=agent_id,
        type=type,
        payload=payload or {},
    )
    session.add(event)
    return event
