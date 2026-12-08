"""What one agent run is estimated to cost, from the token counts the API reported and a list-price table.

This is the cost of evaluating the agent (SPEC §11, "cost per scenario"). It has nothing to do with claim money,
which only the simulator and the tools compute (CLAUDE.md invariant 1), and the agent never sees it. Decimal
throughout; a float is refused.

Every figure made here is an estimate from list prices, not a billed amount: no invoice was read, and discounts,
batch pricing or a price change after `PRICE_READ` are not in it.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

PRICE_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"
PRICE_READ = "2026-12-08"  # the day the orchestrator had the page fetched; the page carries no "last updated" date
PRICE_SUPPLIED_BY = "the orchestrator of story #38"  # who read the page and gave the four prices below
LABEL = "estimate from list prices, not a billed amount"
PER = Decimal(1_000_000)

# The API's own usage field -> what the price page calls it.
TOKEN_FIELDS: tuple[str, ...] = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

# USD per million tokens, per model. Cache writes are the 5-minute kind (the loop sends a plain `ephemeral`).
# STATED by the orchestrator for story #38, who had PRICE_SOURCE fetched on PRICE_READ (row "Claude Sonnet 5.5":
# base input 2, 5-minute cache writes 2.50, cache hits 0.10, output 10 per million tokens; the page itself points
# to claude.com/pricing as the most current source). The builder who wrote this file did not open the page: the
# four figures are not verified here against it.
USD_PER_MILLION_TOKENS: dict[str, dict[str, Decimal]] = {
    "claude-sonnet-5-5": {
        "input_tokens": Decimal("2.00"),
        "output_tokens": Decimal("10.00"),
        "cache_creation_input_tokens": Decimal("2.50"),
        "cache_read_input_tokens": Decimal("0.10"),
    },
}


class UnknownPrice(LookupError):
    """The table holds no price for this model. No other model's price is used in its place."""


def _count(field: str, value: object) -> Decimal:
    if type(value) is not int:
        raise TypeError(f"{field}: a token count is a whole number, found {value!r}")
    if value < 0:
        raise ValueError(f"{field}: a token count cannot be negative, found {value}")
    return Decimal(value)


def estimate_usd(
    tokens: Mapping[str, object], model: str, prices: Mapping[str, Mapping[str, Decimal]] = USD_PER_MILLION_TOKENS
) -> Decimal:
    """Σ token count × price per million tokens / 1,000,000, exactly. Every one of `TOKEN_FIELDS` must be given."""
    if model not in prices:
        raise UnknownPrice(f"no list price is recorded for the model {model!r}")
    table = prices[model]
    return sum((_count(field, tokens[field]) * table[field] for field in TOKEN_FIELDS), Decimal(0)) / PER
