"""Price list import (pricing_db) from the UI."""

import tempfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, UploadFile, status

from app.db import get_sessionmaker
from app.files.service import safe_filename
from mcp_servers.pricing_db import import_file, stats

router = APIRouter(prefix="/api/prices", tags=["prices"])


@router.post("/import")
async def import_prices(
    file: UploadFile,
    source: Annotated[str, Form(min_length=1, max_length=200)],
) -> dict[str, Any]:
    """Import a CSV/XLSX price list. `source` names where the prices come from."""
    name = safe_filename(file.filename or "fiyatlar.csv")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_bytes(await file.read())
        try:
            with get_sessionmaker().begin() as s:
                report = import_file(s, path, source=source)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return {"imported": report.imported, "skipped": report.skipped}


@router.get("/stats")
def price_stats() -> dict[str, Any]:
    with get_sessionmaker()() as s:
        return stats(s)
