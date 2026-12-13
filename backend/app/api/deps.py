"""FastAPI dependencies: board and agent registry live on `app.state`."""

from fastapi import Request

from app.agents.cards import AgentRegistry
from app.board.service import Board


def get_board(request: Request) -> Board:
    board: Board = request.app.state.board
    return board


def get_registry(request: Request) -> AgentRegistry:
    registry: AgentRegistry = request.app.state.registry
    return registry
