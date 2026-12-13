"""Project File: versioned, sectioned JSON. Every write creates a new revision."""

import uuid
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.events.recorder import EventType, record_event
from app.models import ProjectFileRevision, ProjectSection
from app.schemas.project_file import validate_section


def write_section(
    session: Session,
    *,
    project_id: uuid.UUID,
    section: ProjectSection,
    data: Any,
    task_id: uuid.UUID | None = None,
    agent_id: str | None = None,
    written_by: str | None = None,
) -> ProjectFileRevision:
    """Append a new revision of `section`. Must run inside the caller's transaction.

    `data` is validated against the section schema first (SectionValidationError).
    """
    data = validate_section(section, data)
    # Serialise writers of the same section so revision numbers are gap-free and unique.
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"project_file:{project_id}:{section.value}"},
    )
    current = session.scalar(
        select(func.max(ProjectFileRevision.revision)).where(
            ProjectFileRevision.project_id == project_id,
            ProjectFileRevision.section == section,
        )
    )
    revision = ProjectFileRevision(
        project_id=project_id,
        section=section,
        revision=(current or 0) + 1,
        written_by_task=task_id,
        written_by_agent=agent_id or written_by,
        data=data,
    )
    session.add(revision)
    record_event(
        session,
        project_id=project_id,
        task_id=task_id,
        agent_id=agent_id,
        type=EventType.PROJECT_FILE_UPDATED,
        payload={
            "section": section.value,
            "revision": revision.revision,
            "written_by": agent_id or written_by,
        },
    )
    return revision


def latest_section(
    session: Session, *, project_id: uuid.UUID, section: ProjectSection
) -> ProjectFileRevision | None:
    return session.scalar(
        select(ProjectFileRevision)
        .where(
            ProjectFileRevision.project_id == project_id,
            ProjectFileRevision.section == section,
        )
        .order_by(ProjectFileRevision.revision.desc())
        .limit(1)
    )
