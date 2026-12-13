"""Liveness / readiness endpoint."""

from typing import Literal

import redis
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine

router = APIRouter(tags=["health"])

ComponentStatus = Literal["ok", "error"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: ComponentStatus
    redis: ComponentStatus


def _check_database() -> ComponentStatus:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        return "error"
    return "ok"


def _check_redis() -> ComponentStatus:
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        client.ping()
    except Exception:
        return "error"
    return "ok"


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    database = _check_database()
    redis_status = _check_redis()
    overall: Literal["ok", "degraded"] = (
        "ok" if database == "ok" and redis_status == "ok" else "degraded"
    )
    return HealthResponse(status=overall, database=database, redis=redis_status)
