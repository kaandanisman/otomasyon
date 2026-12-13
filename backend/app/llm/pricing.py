"""List prices (USD per million tokens) used for the cost counter.

These are estimates for the office's own budget display, not an invoice. Unknown models
are priced like the default model and flagged so the UI can say "tahmini".
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPrice:
    input: float
    output: float
    cache_write: float
    cache_read: float


PRICES: dict[str, ModelPrice] = {
    "claude-fable-5-2": ModelPrice(8.00, 40.00, 10.00, 0.20),
    "claude-opus-5-5": ModelPrice(4.00, 20.00, 5.00, 0.20),
    "claude-opus-5": ModelPrice(5.00, 25.00, 6.25, 0.50),
    "claude-opus-4-8": ModelPrice(5.00, 25.00, 6.25, 0.50),
    "claude-sonnet-5-5": ModelPrice(2.00, 10.00, 2.50, 0.10),
    "claude-sonnet-5": ModelPrice(2.00, 10.00, 2.50, 0.20),
    "claude-haiku-5-5": ModelPrice(0.10, 0.50, 0.125, 0.01),
}
FALLBACK_PRICE_MODEL = "claude-opus-5-5"
# Web search is billed per search ($10 per 1000) on top of tokens.
WEB_SEARCH_USD = 0.01


def price_for(model: str) -> tuple[ModelPrice, bool]:
    """(price, known). Unknown models get the default model's price and known=False."""
    price = PRICES.get(model)
    if price is not None:
        return price, True
    return PRICES[FALLBACK_PRICE_MODEL], False


def cost_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> tuple[float, bool]:
    price, known = price_for(model)
    total = (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_write_tokens * price.cache_write
        + cache_read_tokens * price.cache_read
    ) / 1_000_000
    return total, known
