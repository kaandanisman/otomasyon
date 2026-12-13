"""Fan-out of committed events to Redis pub/sub (one channel per project).

Events are written to Postgres inside the business transaction; only after that
transaction commits are they published, so subscribers never see rolled-back changes.
Publishing is best effort: Postgres is the source of truth and WebSocket clients
replay from it on (re)connect.
"""

import json
import logging
import uuid
from typing import Any, Protocol

import redis

from app.config import get_settings
from app.models import Event

log = logging.getLogger("app.events")


def project_channel(project_id: uuid.UUID | str) -> str:
    return f"ofis:project:{project_id}:events"


def event_message(event: Event) -> dict[str, Any]:
    """Wire format shared by WebSocket replay and live messages (docs/TASARIM.md §7.2)."""
    return {
        "id": event.id,
        "type": event.type,
        "ts": event.created_at.isoformat(),
        "project_id": str(event.project_id),
        "task_id": str(event.task_id) if event.task_id else None,
        "agent_id": event.agent_id,
        "data": event.payload,
    }


class EventPublisher(Protocol):
    def publish(self, message: dict[str, Any]) -> None: ...


class RedisPublisher:
    def __init__(self, url: str | None = None) -> None:
        self._url = url
        self._client: redis.Redis | None = None

    def _redis(self) -> redis.Redis:
        if self._client is None:
            self._client = redis.Redis.from_url(
                self._url or get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1
            )
        return self._client

    def publish(self, message: dict[str, Any]) -> None:
        try:
            self._redis().publish(project_channel(message["project_id"]), json.dumps(message))
        except Exception:
            log.warning(
                "event %s could not be published to Redis", message.get("id"), exc_info=True
            )


_publisher: EventPublisher = RedisPublisher()


def get_publisher() -> EventPublisher:
    return _publisher


def set_publisher(publisher: EventPublisher) -> EventPublisher:
    """Swap the publisher (tests). Returns the previous one."""
    global _publisher
    previous, _publisher = _publisher, publisher
    return previous
