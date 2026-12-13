"""Names of the tools the `claude` runtime provides (as written in agent cards)."""

READ = "project_file.read"
WRITE = "project_file.write"
SAY = "say"
PROPOSE_PLAN = "task_board.propose_plan"

EPLAN_INSPECT = "eplan_reader.inspect_file"
EPLAN_PARTS = "eplan_reader.read_parts_list"
EPLAN_PLC = "eplan_reader.read_plc_assignment"
PRICE_LOOKUP = "pricing_db.lookup"
EXCEL_QUOTE = "excel_writer.create_quote"

# Run by Anthropic's servers (no local code): web search and page fetch with sources.
WEB_SEARCH = "web.search"
WEB_FETCH = "web.fetch"
SERVER_TOOLS: dict[str, dict[str, object]] = {
    WEB_SEARCH: {"type": "web_search_20260318", "name": "web_search", "max_uses": 8},
    WEB_FETCH: {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 12},
}

BUILTIN_TOOLS: frozenset[str] = frozenset(
    {
        READ,
        WRITE,
        SAY,
        PROPOSE_PLAN,
        EPLAN_INSPECT,
        EPLAN_PARTS,
        EPLAN_PLC,
        PRICE_LOOKUP,
        EXCEL_QUOTE,
        *SERVER_TOOLS,
    }
)
