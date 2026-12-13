"""Scripted LLM client for tests: no network, fully deterministic.

Each step is either a ready `LLMResponse` or a function of the request (so a test can
answer based on the tool results it got back). Use the helpers to build responses.
"""

import itertools
from collections.abc import Callable, Iterable
from typing import Any

from app.llm.client import LLMError, LLMRequest
from app.llm.types import LLMResponse, TokenUsage, UsageIteration

Step = LLMResponse | LLMError | Callable[[LLMRequest], LLMResponse]

_ids = itertools.count(1)


def usage(
    model: str = "claude-opus-5-5", input_tokens: int = 1000, output_tokens: int = 200
) -> TokenUsage:
    return TokenUsage((UsageIteration(model, input_tokens, output_tokens),))


def tool_call(
    name: str,
    tool_input: dict[str, Any],
    *,
    text: str | None = None,
    model: str = "claude-opus-5-5",
    input_tokens: int = 1000,
    output_tokens: int = 200,
) -> LLMResponse:
    content: list[dict[str, Any]] = []
    if text:
        content.append({"type": "text", "text": text})
    content.append(
        {"type": "tool_use", "id": f"toolu_{next(_ids):04d}", "name": name, "input": tool_input}
    )
    return LLMResponse(
        model=model,
        stop_reason="tool_use",
        content=content,
        usage=usage(model, input_tokens, output_tokens),
    )


def final_text(
    text: str,
    *,
    model: str = "claude-opus-5-5",
    input_tokens: int = 1000,
    output_tokens: int = 100,
    stop_reason: str = "end_turn",
) -> LLMResponse:
    return LLMResponse(
        model=model,
        stop_reason=stop_reason,
        content=[{"type": "text", "text": text}],
        usage=usage(model, input_tokens, output_tokens),
    )


def refusal(model: str = "claude-opus-5-5") -> LLMResponse:
    return LLMResponse(
        model=model,
        stop_reason="refusal",
        content=[],
        usage=usage(model, 500, 0),
        stop_details={"type": "refusal", "category": "cyber"},
    )


class ScriptedLLMClient:
    def __init__(self, steps: Iterable[Step]) -> None:
        self._steps = list(steps)
        self.requests: list[LLMRequest] = []

    def create(self, request: LLMRequest) -> LLMResponse:
        # Snapshot: the executor keeps appending to the same messages list.
        self.requests.append(
            LLMRequest(
                model=request.model,
                system=request.system,
                messages=[dict(m) for m in request.messages],
                tools=list(request.tools),
                max_tokens=request.max_tokens,
                effort=request.effort,
            )
        )
        if not self._steps:
            raise AssertionError("ScriptedLLMClient: senaryoda beklenmeyen ek LLM çağrısı")
        step = self._steps.pop(0)
        if isinstance(step, LLMError):
            raise step
        if isinstance(step, LLMResponse):
            return step
        return step(request)

    @property
    def remaining(self) -> int:
        return len(self._steps)
