"""Writes events to the append-only `events` table and publishes them after commit.

Events are recorded in the same transaction as the state change they describe, so the
log never disagrees with the data. After the transaction commits they are fanned out
through Redis to WebSocket clients (app.events.publisher).
"""

import uuid
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from app.events.publisher import event_message, get_publisher
from app.models import Event

_PENDING = "pending_events"


class EventType:
    PROJECT_CREATED = "project.created"
    TASK_CREATED = "task.created"
    TASK_UPDATED = "task.updated"
    AGENT_STATUS = "agent.status"
    AGENT_SPEECH = "agent.speech"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_RESOLVED = "approval.resolved"
    PROJECT_FILE_UPDATED = "project_file.updated"
    ARTIFACT_CREATED = "artifact.created"
    UPLOAD_CREATED = "upload.created"
    LLM_CALL = "llm.call"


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
    session.info.setdefault(_PENDING, []).append(event)
    return event


@sa_event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    pending: list[Event] = session.info.pop(_PENDING, [])
    publisher = get_publisher()
    for ev in sorted(pending, key=lambda e: e.id):
        publisher.publish(event_message(ev))


@sa_event.listens_for(Session, "after_rollback")
def _discard_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)
