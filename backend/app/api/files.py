"""Uploads, artifacts and the Project File as seen by people (the UI)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import get_board
from app.board.service import Board
from app.files.service import MAX_UPLOAD_BYTES, FileStore, absolute
from app.models import ProjectSection
from app.schemas.files import AnswerCreate, ArtifactRead, SectionRevisionRead, UploadRead

router = APIRouter(tags=["files"])


def get_files(request: Request) -> FileStore:
    files: FileStore = request.app.state.files
    return files


BoardDep = Annotated[Board, Depends(get_board)]
FilesDep = Annotated[FileStore, Depends(get_files)]

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.post(
    "/api/projects/{project_id}/uploads",
    response_model=list[UploadRead],
    status_code=status.HTTP_201_CREATED,
)
async def upload_files(
    project_id: uuid.UUID, files: list[UploadFile], store: FilesDep
) -> list[UploadRead]:
    saved: list[UploadRead] = []
    for file in files:
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            upload = store.save_upload(
                project_id, file.filename or "dosya", content, file.content_type or ""
            )
        except ValueError as exc:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
        saved.append(UploadRead.model_validate(upload))
    return saved


@router.get("/api/projects/{project_id}/uploads", response_model=list[UploadRead])
def list_uploads(project_id: uuid.UUID, store: FilesDep) -> list[UploadRead]:
    return [UploadRead.model_validate(u) for u in store.list_uploads(project_id)]


@router.get("/api/uploads/{upload_id}/download")
def download_upload(upload_id: uuid.UUID, store: FilesDep) -> FileResponse:
    upload = store.get_upload(upload_id)
    return FileResponse(absolute(upload.path), filename=upload.filename)


@router.get("/api/projects/{project_id}/artifacts", response_model=list[ArtifactRead])
def list_artifacts(project_id: uuid.UUID, store: FilesDep) -> list[ArtifactRead]:
    return [ArtifactRead.model_validate(a) for a in store.list_artifacts(project_id)]


@router.get("/api/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: uuid.UUID, store: FilesDep) -> FileResponse:
    artifact = store.get_artifact(artifact_id)
    media = XLSX if artifact.filename.endswith(".xlsx") else None
    return FileResponse(absolute(artifact.path), filename=artifact.filename, media_type=media)


@router.get("/api/projects/{project_id}/project-file", response_model=list[SectionRevisionRead])
def project_file(project_id: uuid.UUID, board: BoardDep) -> list[SectionRevisionRead]:
    board.get_project(project_id)
    return [SectionRevisionRead.model_validate(r) for r in board.project_file(project_id)]


@router.get(
    "/api/projects/{project_id}/project-file/{section}",
    response_model=list[SectionRevisionRead],
)
def section_history(
    project_id: uuid.UUID, section: ProjectSection, board: BoardDep
) -> list[SectionRevisionRead]:
    board.get_project(project_id)
    return [
        SectionRevisionRead.model_validate(r) for r in board.section_history(project_id, section)
    ]


@router.post(
    "/api/projects/{project_id}/open-questions/{question_id}/answer",
    response_model=SectionRevisionRead,
)
def answer_question(
    project_id: uuid.UUID, question_id: str, body: AnswerCreate, board: BoardDep
) -> SectionRevisionRead:
    revision = board.answer_open_question(
        project_id, question_id, body.answer, answered_by=body.answered_by
    )
    return SectionRevisionRead.model_validate(revision)
