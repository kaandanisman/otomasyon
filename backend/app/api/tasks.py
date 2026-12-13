import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_board
from app.board.service import Board
from app.schemas.task import TaskRead

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.get("/{task_id}", response_model=TaskRead)
def get_task(task_id: uuid.UUID, board: Annotated[Board, Depends(get_board)]) -> TaskRead:
    return TaskRead.model_validate(board.get_task(task_id))
