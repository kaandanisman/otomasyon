"""Run as an MCP server over stdio (for MCP clients outside the office):

    uv run --project backend python -m mcp_servers.eplan_reader --root /path/to/exports

Inside the office the same functions are called in-process by the agent tools.
"""

import argparse
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from mcp_servers.eplan_reader import reader


def build_server(root: Path) -> MCPServer:
    server = MCPServer("eplan_reader")
    base = root.resolve()

    def resolve(file: str) -> Path:
        path = (base / file).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            raise reader.ReadError(f"Dosya bulunamadı: {file}")
        return path

    @server.tool(description="Bir dosyanın sütunlarını, örnek satırlarını ve türünü gösterir.")
    def inspect_file(file: str) -> dict[str, Any]:
        return reader.inspect_file(resolve(file))

    @server.tool(description="EPLAN parça listesini okur: parça bazında BOM ve cihaz satırları.")
    def read_parts_list(file: str) -> dict[str, Any]:
        return reader.read_parts_list(resolve(file))

    @server.tool(description="PLC atama listesini okur: IEC adresli I/O listesi.")
    def read_plc_assignment(file: str) -> dict[str, Any]:
        return reader.read_plc_assignment(resolve(file))

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="okunacak dosyaların klasörü")
    args = parser.parse_args()
    build_server(Path(args.root)).run("stdio")


if __name__ == "__main__":
    main()
