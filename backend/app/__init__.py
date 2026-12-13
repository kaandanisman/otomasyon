"""Dijital Otomasyon Ofisi backend.

`generators/` and `mcp_servers/` live at the repository root (shared with tools outside the
backend); make them importable whichever directory a process starts in.
"""

import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.append(_REPO_ROOT)
