"""AnthropicLLMClient against a mocked HTTP transport: request shape and usage parsing."""

import json
from typing import Any

import httpx2 as httpx
import pytest

from app.llm import AnthropicLLMClient, LLMError, LLMRequest

TOOL = {
    "name": "say",
    "description": "x",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    },
}


def client_returning(status: int, body: dict[str, Any], seen: list[dict[str, Any]]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            {
                "url": str(request.url),
                "beta": request.headers.get("anthropic-beta"),
                "body": json.loads(request.content),
            }
        )
        return httpx.Response(status, json=body)

    return AnthropicLLMClient(
        "test-key", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )


MESSAGE = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-opus-5-5",
    "stop_reason": "tool_use",
    "stop_sequence": None,
    "content": [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {
            "type": "fallback",
            "from": {"model": "claude-opus-5-5"},
            "to": {"model": "claude-opus-4-8"},
            "trigger": {"type": "refusal", "category": "cyber"},
        },
        {"type": "text", "text": "Bakıyorum"},
        {"type": "tool_use", "id": "toolu_1", "name": "say", "input": {"text": "Merhaba"}},
    ],
    "usage": {
        "input_tokens": 1000,
        "output_tokens": 100,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "iterations": [
            {
                "type": "message",
                "model": "claude-opus-5-5",
                "input_tokens": 1000,
                "output_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            },
            {
                "type": "fallback_message",
                "model": "claude-opus-4-8",
                "input_tokens": 1000,
                "output_tokens": 100,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 2000,
            },
        ],
    },
}


def test_request_shape_and_response_parsing() -> None:
    seen: list[dict[str, Any]] = []
    client = client_returning(200, MESSAGE, seen)
    response = client.create(
        LLMRequest(
            model="claude-opus-5-5",
            system="sistem",
            messages=[{"role": "user", "content": "selam"}],
            tools=[TOOL],
            max_tokens=16000,
            effort="high",
        )
    )
    [call] = seen
    body = call["body"]
    assert call["url"].endswith("/v1/messages")
    assert "server-side-fallback-2026-07-01" in call["beta"]
    assert body["fallbacks"] == "default"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "high"}
    assert body["cache_control"] == {"type": "ephemeral"}
    assert body["tools"] == [TOOL] and body["system"] == "sistem"
    assert "tool_choice" not in body  # forced tool choice is rejected on this model

    assert response.stop_reason == "tool_use" and response.fallback_used
    assert response.text == "Bakıyorum"
    assert response.tool_uses[0]["input"] == {"text": "Merhaba"}
    # Blocks are kept verbatim to be sent back: wire names ("from"), thinking signature.
    assert response.content[0] == {"type": "thinking", "thinking": "", "signature": "sig"}
    assert response.content[1]["from"] == {"model": "claude-opus-5-5"}
    # Both attempts are counted, each at its own model's price.
    assert response.usage.total_tokens == 1000 + 1000 + 100 + 2000
    expected = (1000 * 4.0 + 1000 * 5.0 + 100 * 25.0 + 2000 * 0.5) / 1_000_000
    assert response.usage.cost_usd == pytest.approx(expected)


@pytest.mark.parametrize(("status", "retryable"), [(400, False), (529, True), (429, True)])
def test_errors_are_classified(status: int, retryable: bool) -> None:
    client = client_returning(status, {"type": "error", "error": {"type": "x", "message": "m"}}, [])
    with pytest.raises(LLMError) as exc:
        client.create(LLMRequest(model="claude-opus-5-5", system="s", messages=[]))
    assert exc.value.retryable is retryable


def test_missing_credentials_fail_clearly(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    client = AnthropicLLMClient(None, max_retries=0)
    with pytest.raises(LLMError) as exc:
        client.create(LLMRequest(model="claude-opus-5-5", system="s", messages=[]))
    assert exc.value.retryable is False and "ANTHROPIC_API_KEY" in str(exc.value)
