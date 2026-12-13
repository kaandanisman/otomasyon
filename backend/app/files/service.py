"""Project files on disk: uploads from the user, artifacts produced by agents.

Files live under STORAGE_DIR/projects/<project_id>/{uploads,artifacts}/; the database
keeps the metadata and a path relative to STORAGE_DIR. Agents never get raw paths from
the model: they name an upload, and the name is resolved inside its own project only.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.board.errors import NotFoundError
from app.config import get_settings
from app.events.recorder import EventType, record_event
from app.models import Artifact, Project, Upload

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def storage_root() -> Path:
    return get_settings().storage_dir


def safe_filename(name: str) -> str:
    base = Path(name.replace("\\", "/")).name.strip() or "dosya"
    cleaned = _SAFE.sub("_", base).strip("._") or "dosya"
    return cleaned[:120]


def absolute(relative: str) -> Path:
    root = storage_root().resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise NotFoundError("Geçersiz dosya yolu")
    return path


@dataclass(frozen=True)
class StagedArtifact:
    """A file an agent produced during a run; registered when the task completes."""

    kind: str
    filename: str
    path: str  # relative to STORAGE_DIR
    size: int


def artifact_target(project_id: uuid.UUID, filename: str) -> tuple[str, Path]:
    """(relative path, absolute path) for a new artifact file."""
    relative = f"projects/{project_id}/artifacts/{uuid.uuid4().hex[:8]}_{safe_filename(filename)}"
    path = absolute(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    return relative, path


class FileStore:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    # ------------------------------------------------------------------ uploads

    def save_upload(
        self, project_id: uuid.UUID, filename: str, content: bytes, content_type: str = ""
    ) -> Upload:
        if len(content) > MAX_UPLOAD_BYTES:
            raise ValueError(f"Dosya çok büyük (en fazla {MAX_UPLOAD_BYTES // 1024 // 1024} MB)")
        upload_id = uuid.uuid4()
        relative = f"projects/{project_id}/uploads/{upload_id.hex[:12]}/{safe_filename(filename)}"
        with self._sessions.begin() as s:
            if s.get(Project, project_id) is None:
                raise NotFoundError(f"Proje bulunamadı: {project_id}")
            path = absolute(relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            upload = Upload(
                id=upload_id,
                project_id=project_id,
                filename=Path(filename.replace("\\", "/")).name or "dosya",
                path=relative,
                size=len(content),
                content_type=content_type,
                sha256=hashlib.sha256(content).hexdigest(),
            )
            s.add(upload)
            s.flush()
            record_event(
                s,
                project_id=project_id,
                type=EventType.UPLOAD_CREATED,
                payload={
                    "upload_id": str(upload.id),
                    "filename": upload.filename,
                    "size": upload.size,
                },
            )
            s.flush()
            s.refresh(upload)
            return upload

    def list_uploads(self, project_id: uuid.UUID) -> list[Upload]:
        with self._sessions() as s:
            return list(
                s.scalars(
                    select(Upload)
                    .where(Upload.project_id == project_id)
                    .order_by(Upload.created_at, Upload.filename)
                )
            )

    def get_upload(self, upload_id: uuid.UUID) -> Upload:
        with self._sessions() as s:
            upload = s.get(Upload, upload_id)
            if upload is None:
                raise NotFoundError(f"Dosya bulunamadı: {upload_id}")
            return upload

    def find_upload(self, project_id: uuid.UUID, filename: str) -> Upload:
        """The newest upload of this project with that file name."""
        matches = [u for u in self.list_uploads(project_id) if u.filename == filename]
        if not matches:
            names = ", ".join(sorted({u.filename for u in self.list_uploads(project_id)})) or "-"
            raise NotFoundError(f"Projede böyle bir dosya yok: {filename!r}. Mevcut: {names}")
        return matches[-1]

    # ---------------------------------------------------------------- artifacts

    def list_artifacts(self, project_id: uuid.UUID) -> list[Artifact]:
        with self._sessions() as s:
            return list(
                s.scalars(
                    select(Artifact)
                    .where(Artifact.project_id == project_id)
                    .order_by(Artifact.created_at)
                )
            )

    def get_artifact(self, artifact_id: uuid.UUID) -> Artifact:
        with self._sessions() as s:
            artifact = s.get(Artifact, artifact_id)
            if artifact is None:
                raise NotFoundError(f"Çıktı bulunamadı: {artifact_id}")
            return artifact


def register_artifact(
    s: Session,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID | None,
    agent_id: str | None,
    staged: StagedArtifact,
) -> Artifact:
    """Insert an artifact row and its `artifact.created` event inside the caller's transaction."""
    artifact = Artifact(
        project_id=project_id,
        task_id=task_id,
        agent_id=agent_id,
        kind=staged.kind,
        filename=staged.filename,
        path=staged.path,
        size=staged.size,
    )
    s.add(artifact)
    s.flush()
    record_event(
        s,
        project_id=project_id,
        task_id=task_id,
        agent_id=agent_id,
        type=EventType.ARTIFACT_CREATED,
        payload={
            "artifact_id": str(artifact.id),
            "kind": artifact.kind,
            "name": artifact.filename,
            "size": artifact.size,
        },
    )
    return artifact
