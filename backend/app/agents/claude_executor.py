"""`runtime: claude` executor: the model works the task in a tool loop.

Card -> system prompt (prompt file), allowed tools, limits. The loop is ours (Messages
API, not the Claude Agent SDK) so that only the card's tools exist, every call's tokens
and cost are counted and audited, and tests can swap in a scripted client.

Nothing the model produces is committed during the run: Project File writes and plans
are validated by the tools and staged; the board commits them atomically when the task
completes (or drops them when it fails).
"""

import json
import logging
from datetime import date
from typing import Any

from app.agents.cards import AgentCard
from app.agents.executors import (
    ExecutionResult,
    ExecutorError,
    RuntimeOptions,
    TaskCancelledError,
    TaskContext,
)
from app.agents.tool_names import PROPOSE_PLAN, SERVER_TOOLS
from app.agents.tools import (
    RunState,
    Tool,
    ToolInputError,
    build_tools,
    readable_sections,
    writable_sections,
)
from app.llm import AnthropicLLMClient, LLMClient, LLMError, LLMRequest, LLMResponse

log = logging.getLogger("app.agents.claude")

MAX_NUDGES = 2
MAX_PAUSES = 5  # server-tool loops (web search) the API paused; resumed this many times
SUMMARY_LIMIT = 2000
TOOL_RESULT_LIMIT = 60_000


class ClaudeExecutor:
    def __init__(self, card: AgentCard, options: RuntimeOptions) -> None:
        assert card.system_prompt is not None  # enforced by the card schema
        self._card = card
        self._options = options
        self._model = card.model or options.model
        self._system = (options.prompts_root / card.system_prompt).read_text(encoding="utf-8")
        self._client: LLMClient = options.llm_client or AnthropicLLMClient(options.api_key)

    def run(self, task: TaskContext) -> ExecutionResult:
        return _Run(self, task).execute()


class _Run:
    """State of one task run: conversation, staged results, token and cost counters."""

    def __init__(self, executor: ClaudeExecutor, task: TaskContext) -> None:
        self.ex = executor
        self.card = executor._card
        self.task = task
        self.state = RunState()
        self.tools = {t.definition["name"]: t for t in build_tools(self.card, task, self.state)}
        self.server_tools = [dict(d) for n, d in SERVER_TOOLS.items() if n in self.card.tools]
        self.container: str | None = None
        self.used_tokens = 0
        self.cost_usd = 0.0
        self.tool_calls = 0
        remaining_budget = max(task.budget_tokens - task.used_tokens, 0)
        self.token_limit = min(self.card.limits.max_tokens_per_task, remaining_budget)
        self.messages: list[dict[str, Any]] = [{"role": "user", "content": self._task_brief()}]

    # ------------------------------------------------------------------ the loop

    def execute(self) -> ExecutionResult:
        nudges = 0
        pauses = 0
        while True:
            if self.task.cancelled.is_set():
                raise TaskCancelledError()
            response = self._call()
            self.messages.append({"role": "assistant", "content": response.content})
            if response.container_id:
                self.container = response.container_id
            self._report_server_tools(response)

            if response.stop_reason == "pause_turn":
                # The server paused its own tool loop: re-send as is, no extra user turn.
                pauses += 1
                if pauses > MAX_PAUSES:
                    raise self._error("Sunucu araç döngüsü çok uzun sürdü", retryable=True)
                continue

            if response.stop_reason == "refusal":
                raise self._error(
                    "Model isteği reddetti (refusal"
                    + (
                        f": {response.stop_details.get('category')}"
                        if response.stop_details
                        else ""
                    )
                    + ")",
                    retryable=False,
                )
            if response.stop_reason == "max_tokens":
                raise self._error("Model yanıtı max_tokens sınırında kesildi", retryable=True)
            if response.stop_reason == "tool_use" and response.tool_uses:
                self.messages.append({"role": "user", "content": self._run_tools(response)})
                continue
            if response.stop_reason not in ("end_turn", "stop_sequence", "tool_use"):
                raise self._error(
                    f"Beklenmeyen stop_reason: {response.stop_reason}", retryable=True
                )

            missing = self._missing_work()
            if missing:
                nudges += 1
                if nudges > MAX_NUDGES:
                    raise self._error("Görev eksik bırakıldı: " + missing, retryable=True)
                self.messages.append(
                    {"role": "user", "content": f"Görev henüz bitmedi: {missing}. Lütfen tamamla."}
                )
                continue
            return self._result(response.text)

    def _call(self) -> LLMResponse:
        request = LLMRequest(
            model=self.ex._model,
            system=self.ex._system,
            messages=self.messages,
            tools=[t.definition for t in self.tools.values()] + self.server_tools,
            max_tokens=self.ex._options.max_tokens,
            effort=self.ex._options.effort,
            container=self.container,
        )
        try:
            response = self.ex._client.create(request)
        except LLMError as exc:
            raise self._error(str(exc), retryable=exc.retryable) from exc

        usage = response.usage
        self.used_tokens += usage.total_tokens
        self.cost_usd += usage.cost_usd
        self.task.record_llm_call(
            {
                "model": response.model,
                "stop_reason": response.stop_reason,
                "fallback_used": response.fallback_used,
                "tools": [b.get("name") for b in response.tool_uses + response.server_tool_uses],
                **usage.as_dict(),
                "task_used_tokens": self.task.used_tokens + self.used_tokens,
                "task_cost_usd": round(self.cost_usd, 6),
            }
        )
        if self.used_tokens > self.token_limit:
            raise self._error(
                f"Token bütçesi aşıldı ({self.task.used_tokens + self.used_tokens} / "
                f"{self.task.used_tokens + self.token_limit})",
                retryable=False,
            )
        return response

    def _report_server_tools(self, response: LLMResponse) -> None:
        for block in response.server_tool_uses:
            args = block.get("input") if isinstance(block.get("input"), dict) else {}
            assert isinstance(args, dict)
            if block.get("name") == "web_search":
                self.task.set_activity(f"Web'de aranıyor: {str(args.get('query', ''))[:80]}")
            elif block.get("name") == "web_fetch":
                self.task.set_activity(f"Sayfa okunuyor: {str(args.get('url', ''))[:80]}")

    def _run_tools(self, response: LLMResponse) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for block in response.tool_uses:
            self.tool_calls += 1
            if self.tool_calls > self.card.limits.max_tool_calls:
                raise self._error(
                    f"Araç çağrısı sınırı aşıldı ({self.card.limits.max_tool_calls})",
                    retryable=False,
                )
            tool = self.tools.get(str(block.get("name")))
            args = block.get("input") if isinstance(block.get("input"), dict) else {}
            assert isinstance(args, dict)
            if tool is None:
                content, is_error = f"Bu ajanın böyle bir aracı yok: {block.get('name')}", True
            else:
                content, is_error = self._run_tool(tool, args)
            result: dict[str, Any] = {
                "type": "tool_result",
                "tool_use_id": block["id"],
                "content": content[:TOOL_RESULT_LIMIT],
            }
            if is_error:
                result["is_error"] = True
            results.append(result)
        return results

    def _run_tool(self, tool: Tool, args: dict[str, Any]) -> tuple[str, bool]:
        activity = tool.activity(args)
        if activity:
            self.task.set_activity(activity)
        try:
            return tool.run(args), False
        except ToolInputError as exc:
            return str(exc), True

    # ------------------------------------------------------------------ helpers

    def _missing_work(self) -> str:
        parts: list[str] = []
        if (
            self.task.input.get("expects_plan")
            and self.state.plan is None
            and any(t.card_name == PROPOSE_PLAN for t in self.tools.values())
        ):
            parts.append("görev planı propose_plan ile önerilmedi")
        optional = set(self.task.input.get("optional_sections") or [])
        unwritten = [
            s.value
            for s in writable_sections(self.card, self.task)
            if s not in self.state.outputs and s.value not in optional
        ]
        if unwritten:
            parts.append("yazılmamış bölüm(ler): " + ", ".join(unwritten))
        return "; ".join(parts)

    def _result(self, final_text: str) -> ExecutionResult:
        summary = final_text or self.state.plan_summary or "Görev tamamlandı"
        return ExecutionResult(
            result_summary=summary[:SUMMARY_LIMIT],
            outputs=dict(self.state.outputs),
            used_tokens=self.used_tokens,
            cost_usd=self.cost_usd,
            new_tasks=list(self.state.plan or []),
            artifacts=list(self.state.artifacts),
        )

    def _error(self, message: str, *, retryable: bool) -> ExecutorError:
        return ExecutorError(
            message, retryable=retryable, used_tokens=self.used_tokens, cost_usd=self.cost_usd
        )

    def _task_brief(self) -> str:
        """Per-task user message. The system prompt stays identical across tasks (cache)."""
        brief: dict[str, Any] = {
            "gorev": self.task.title,
            "yetenek": self.task.capability,
            "girdi": self.task.input,
            "yazilacak_bolumler": [s.value for s in writable_sections(self.card, self.task)],
            "okunabilir_bolumler": [s.value for s in readable_sections(self.card)],
            "deneme": self.task.attempt,
            "bugun": date.today().isoformat(),
        }
        uploads = self.task.list_uploads()
        if uploads:
            brief["yuklenen_dosyalar"] = sorted(set(uploads))
        if any(t.card_name == PROPOSE_PLAN for t in self.tools.values()):
            brief["ofisteki_yetenekler"] = sorted(self.task.known_capabilities)
        return (
            "Görev panosundan üstlendiğin görev:\n"
            + json.dumps(brief, ensure_ascii=False, indent=2)
            + "\n\nAraçlarınla görevi tamamla. Bitirdiğinde ne yaptığını 1-3 cümlelik "
            "Türkçe bir özetle bildir."
        )
