import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Identity, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.types import created_at_column, str_enum


class ProjectSection(enum.StrEnum):
    """Sections of the Project File (docs/TASARIM.md §3.2)."""

    meta = "meta"
    process = "process"
    io_list = "io_list"
    devices = "devices"
    bom = "bom"
    plc_ir = "plc_ir"
    hmi_ir = "hmi_ir"
    quote = "quote"
    open_questions = "open_questions"
    notes = "notes"


class ProjectFileRevision(Base):
    """One immutable revision of one Project File section. Latest revision wins."""

    __tablename__ = "project_file_revisions"
    __table_args__ = (UniqueConstraint("project_id", "section", "revision"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    section: Mapped[ProjectSection] = mapped_column(
        str_enum(ProjectSection, "project_section"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    written_by_task: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    written_by_agent: Mapped[str | None] = mapped_column(Text)
    data: Mapped[Any] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = created_at_column()
