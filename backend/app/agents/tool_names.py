"""Names of the tools the `claude` runtime provides (as written in agent cards)."""

READ = "project_file.read"
WRITE = "project_file.write"
SAY = "say"
PROPOSE_PLAN = "task_board.propose_plan"

BUILTIN_TOOLS: frozenset[str] = frozenset({READ, WRITE, SAY, PROPOSE_PLAN})
