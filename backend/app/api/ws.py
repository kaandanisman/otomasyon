"""WebSocket: `/ws/projects/{project_id}?after_id=N`.

On connect the server first subscribes to the project's Redis channel, then replays
every stored event with id > after_id from Postgres, then streams live events. Events
that arrive both ways during the overlap are sent once. Message format:
`{id, type, ts, project_id, task_id, agent_id, data}` (docs/TASARIM.md §7.2).
"""

import asyncio
import contextlib
import json
import logging
import uuid
from typing import Any

import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.board.errors import NotFoundError
from app.board.service import Board
from app.config import get_settings
from app.events.publisher import event_message, project_channel

router = APIRouter()
log = logging.getLogger("app.ws")

REPLAY_PAGE = 1000
WS_NOT_FOUND = 4404


@router.websocket("/ws/projects/{project_id}")
async def project_events(websocket: WebSocket, project_id: uuid.UUID, after_id: int = 0) -> None:
    board: Board = websocket.app.state.board
    try:
        await run_in_threadpool(board.get_project, project_id)
    except NotFoundError:
        await websocket.close(code=WS_NOT_FOUND, reason="Proje bulunamadı")
        return
    await websocket.accept()

    client = aioredis.Redis.from_url(get_settings().redis_url)
    pubsub = client.pubsub()
    try:
        await pubsub.subscribe(project_channel(project_id))
        replayed = await _replay(websocket, board, project_id, after_id)
        receiver = asyncio.create_task(_drain_client(websocket))
        forwarder = asyncio.create_task(_forward_live(websocket, pubsub, replayed))
        _done, pending = await asyncio.wait(
            {receiver, forwarder}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    except WebSocketDisconnect:
        pass
    finally:
        with contextlib.suppress(Exception):
            await pubsub.unsubscribe()
            await pubsub.aclose()
            await client.aclose()


async def _replay(
    websocket: WebSocket, board: Board, project_id: uuid.UUID, after_id: int
) -> set[int]:
    sent: set[int] = set()
    cursor = after_id
    while True:
        events = await run_in_threadpool(
            board.list_events, project_id, after_id=cursor, limit=REPLAY_PAGE
        )
        for event in events:
            await websocket.send_json(event_message(event))
            sent.add(event.id)
        if len(events) < REPLAY_PAGE:
            break
        cursor = events[-1].id
    await websocket.send_json({"type": "replay.done", "data": {"count": len(sent)}})
    return sent


async def _forward_live(websocket: WebSocket, pubsub: Any, replayed: set[int]) -> None:
    while True:
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
        if message is None:
            continue
        payload = json.loads(message["data"])
        if payload.get("id") in replayed:
            replayed.discard(payload["id"])  # sent during replay already
            continue
        await websocket.send_json(payload)


async def _drain_client(websocket: WebSocket) -> None:
    """Returns when the client disconnects (clients send nothing meaningful)."""
    while True:
        await websocket.receive_text()
