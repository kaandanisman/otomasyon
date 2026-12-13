"""Provider-neutral view of one model response, as the executor's tool loop needs it."""

from dataclasses import dataclass, field
from typing import Any

from app.llm.pricing import cost_usd


@dataclass(frozen=True)
class UsageIteration:
    """Tokens of one sampling attempt. A refused attempt plus its fallback are two."""

    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_write_tokens
            + self.cache_read_tokens
        )

    def cost(self) -> tuple[float, bool]:
        return cost_usd(
            self.model,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_write_tokens=self.cache_write_tokens,
            cache_read_tokens=self.cache_read_tokens,
        )


@dataclass(frozen=True)
class TokenUsage:
    iterations: tuple[UsageIteration, ...]

    @property
    def total_tokens(self) -> int:
        return sum(it.total_tokens for it in self.iterations)

    @property
    def cost_usd(self) -> float:
        return sum(it.cost()[0] for it in self.iterations)

    @property
    def price_known(self) -> bool:
        return all(it.cost()[1] for it in self.iterations)

    def as_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": sum(it.input_tokens for it in self.iterations),
            "output_tokens": sum(it.output_tokens for it in self.iterations),
            "cache_write_tokens": sum(it.cache_write_tokens for it in self.iterations),
            "cache_read_tokens": sum(it.cache_read_tokens for it in self.iterations),
            "total_tokens": self.total_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "price_estimated": not self.price_known,
            "models": sorted({it.model for it in self.iterations}),
        }


@dataclass(frozen=True)
class LLMResponse:
    """`content` holds the raw content blocks (JSON dicts) exactly as returned: they are
    sent back unchanged in the next request (thinking and fallback blocks included)."""

    model: str
    stop_reason: str | None
    content: list[dict[str, Any]]
    usage: TokenUsage
    stop_details: dict[str, Any] | None = None
    fallback_used: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(
            str(b.get("text", "")) for b in self.content if b.get("type") == "text"
        ).strip()

    @property
    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]
