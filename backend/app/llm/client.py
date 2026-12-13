"""The LLM client protocol and its Anthropic implementation (Messages API).

Executors depend only on `LLMClient`; tests pass `ScriptedLLMClient` instead, so no test
calls the real API unless it is marked `live`.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

import anthropic
import httpx2 as httpx

from app.llm.types import LLMResponse, TokenUsage, UsageIteration

# Refusal fallbacks: on a policy decline the API re-runs the same request on the model
# Anthropic recommends for that category, inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass(frozen=True)
class LLMRequest:
    model: str
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    max_tokens: int = 16_000
    effort: str = "high"
    container: str | None = None


class LLMError(Exception):
    """The call failed. `retryable` errors (overload, rate limit, network) may succeed later."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class LLMClient(Protocol):
    def create(self, request: LLMRequest) -> LLMResponse: ...


class AnthropicLLMClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        max_retries: int = 3,
        http_client: httpx.Client | None = None,
    ) -> None:
        # No key -> the SDK resolves credentials itself (ANTHROPIC_API_KEY, `ant auth login`).
        self._client = anthropic.Anthropic(
            api_key=api_key or None, max_retries=max_retries, http_client=http_client
        )

    def create(self, request: LLMRequest) -> LLMResponse:
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": request.messages,
            "tools": request.tools,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": request.effort},
            # Cache the stable prefix (tools + system + earlier turns) across the loop.
            "cache_control": {"type": "ephemeral"},
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }
        if request.container:
            params["container"] = request.container
        try:
            message = self._client.beta.messages.create(**params)
        except TypeError as exc:
            if "authentication" not in str(exc):
                raise
            raise LLMError(
                "LLM kimlik bilgisi yok: .env içine ANTHROPIC_API_KEY yazın "
                "(ya da `ant auth login`), veya geliştirme için LLM_MODE=fake kullanın",
                retryable=False,
            ) from exc
        except (anthropic.APIConnectionError, anthropic.RateLimitError) as exc:
            raise LLMError(f"LLM erişilemedi: {exc}", retryable=True) from exc
        except anthropic.InternalServerError as exc:
            raise LLMError(f"LLM sunucu hatası: {exc}", retryable=True) from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(
                f"LLM isteği reddedildi ({exc.status_code}): {exc}", retryable=False
            ) from exc

        content = [block.to_dict() for block in message.content]
        return LLMResponse(
            model=message.model,
            stop_reason=message.stop_reason,
            content=content,
            usage=_usage(message.usage, message.model),
            stop_details=message.stop_details.to_dict() if message.stop_details else None,
            fallback_used=any(b.get("type") == "fallback" for b in content),
            container_id=getattr(getattr(message, "container", None), "id", None),
        )


def _usage(usage: Any, model: str) -> TokenUsage:
    server = getattr(usage, "server_tool_use", None)
    searches = int(getattr(server, "web_search_requests", 0) or 0)
    fetches = int(getattr(server, "web_fetch_requests", 0) or 0)
    tokens = _token_usage(usage, model)
    return TokenUsage(tokens.iterations, web_search_requests=searches, web_fetch_requests=fetches)


def _token_usage(usage: Any, model: str) -> TokenUsage:
    iterations = getattr(usage, "iterations", None) or []
    sampled = [it for it in iterations if it.type in ("message", "fallback_message")]
    if sampled:
        return TokenUsage(
            tuple(
                UsageIteration(
                    model=it.model or model,
                    input_tokens=it.input_tokens,
                    output_tokens=it.output_tokens,
                    cache_write_tokens=it.cache_creation_input_tokens or 0,
                    cache_read_tokens=it.cache_read_input_tokens or 0,
                )
                for it in sampled
            )
        )
    return TokenUsage(
        (
            UsageIteration(
                model=model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_write_tokens=usage.cache_creation_input_tokens or 0,
                cache_read_tokens=usage.cache_read_input_tokens or 0,
            ),
        )
    )
