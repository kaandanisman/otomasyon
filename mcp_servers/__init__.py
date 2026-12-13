"""MCP servers of the office: each exposes deterministic tools over stdio.

Run them from the repository root with the backend's environment, e.g.
`uv run --project backend python -m mcp_servers.pricing_db lookup 3RT2015-1BB41`;
`backend/` is put on the path here so the servers can use the backend's models.
"""

import sys
from pathlib import Path

_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.append(_BACKEND)
