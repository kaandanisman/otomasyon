"""FastAPI application entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents.cards import load_registry
from app.agents.worker import plan_limits
from app.api import agents, files, health, prices, projects, tasks, ws
from app.board.errors import BoardError, NotFoundError
from app.board.service import Board
from app.config import get_settings
from app.db import get_sessionmaker
from app.files.service import FileStore


def create_app(cards_dir: Path | None = None) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # A broken agent card must stop startup with a clear message.
        app.state.registry = load_registry(cards_dir or settings.cards_dir)
        app.state.board = Board(get_sessionmaker(), plan_limits(settings))
        app.state.files = FileStore(get_sessionmaker())
        yield

    app = FastAPI(title="Dijital Otomasyon Ofisi", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(BoardError)
    async def _board_error(request: Request, exc: BoardError) -> JSONResponse:
        code = (
            status.HTTP_404_NOT_FOUND
            if isinstance(exc, NotFoundError)
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        return JSONResponse(status_code=code, content={"detail": str(exc)})

    app.include_router(health.router)
    app.include_router(projects.router)
    app.include_router(tasks.router)
    app.include_router(agents.router)
    app.include_router(files.router)
    app.include_router(prices.router)
    app.include_router(ws.router)
    return app


app = create_app()
