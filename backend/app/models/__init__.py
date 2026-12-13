"""SQLAlchemy models. Import every model module here so Alembic sees them."""

from app.models.approval import Approval, ApprovalDecision
from app.models.base import Base
from app.models.event import Event
from app.models.files import Artifact, Upload
from app.models.pricing import PriceEntry
from app.models.project import Project, ProjectStatus
from app.models.project_file import ProjectFileRevision, ProjectSection
from app.models.task import ACTIVE_STATUSES, TERMINAL_STATUSES, Task, TaskStatus

__all__ = [
    "ACTIVE_STATUSES",
    "TERMINAL_STATUSES",
    "Approval",
    "ApprovalDecision",
    "Artifact",
    "Base",
    "Event",
    "PriceEntry",
    "Project",
    "ProjectFileRevision",
    "ProjectSection",
    "ProjectStatus",
    "Task",
    "TaskStatus",
    "Upload",
]
