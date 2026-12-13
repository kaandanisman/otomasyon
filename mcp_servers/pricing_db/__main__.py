"""pricing_db command line and MCP server.

uv run --project backend python -m mcp_servers.pricing_db import fiyat.xlsx --source "Distribütör X"
uv run --project backend python -m mcp_servers.pricing_db lookup 3RT2015-1BB41 6ES7215-1AG40-0XB0
uv run --project backend python -m mcp_servers.pricing_db serve      # MCP over stdio
"""

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from app.db import get_sessionmaker
from mcp_servers.pricing_db import db


def build_server() -> MCPServer:
    server = MCPServer("pricing_db")

    @server.tool(
        description=(
            "Sipariş numaralarının fiyatlarını kendi fiyat listemizden arar. Her sonuç fiyatın "
            "kaynağını ve tarihini içerir; bulunamayanlar found=false döner."
        )
    )
    def lookup(order_numbers: list[str]) -> list[dict[str, Any]]:
        with get_sessionmaker()() as s:
            return db.lookup(s, order_numbers)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Fiyat veritabanı")
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="CSV/XLSX fiyat listesi içe aktar")
    imp.add_argument("file")
    imp.add_argument("--source", help="fiyat kaynağı (varsayılan: dosya adı)")
    imp.add_argument("--currency", help="dosyada para birimi sütunu yoksa")
    imp.add_argument("--date", help="dosyada tarih sütunu yoksa (YYYY-AA-GG)")
    look = sub.add_parser("lookup", help="sipariş no ile fiyat ara")
    look.add_argument("order_numbers", nargs="+")
    sub.add_parser("serve", help="MCP sunucusu (stdio)")
    args = parser.parse_args()

    if args.command == "serve":
        build_server().run("stdio")
        return
    with get_sessionmaker().begin() as s:
        if args.command == "import":
            report = db.import_file(
                s,
                Path(args.file),
                source=args.source,
                default_currency=args.currency,
                default_date=date.fromisoformat(args.date) if args.date else None,
            )
            print(f"{report.imported} fiyat içe aktarıldı, {len(report.skipped)} satır atlandı")
            for line in report.skipped:
                print("  -", line)
        else:
            print(json.dumps(db.lookup(s, args.order_numbers), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
