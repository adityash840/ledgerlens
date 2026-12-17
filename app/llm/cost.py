"""Token prices (USD per million tokens) for cost tracking. Override with LLM_PRICE_INPUT / LLM_PRICE_OUTPUT."""

from __future__ import annotations

import os

PRICES: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
    # Gemini Flash paid-tier list price (an estimate; the free tier costs nothing).
    "gemini-flash": (0.30, 2.50),
    "gemini-flash-lite": (0.10, 0.40),
    "fake": (0.0, 0.0),
}


def price_for(model: str) -> tuple[float, float]:
    if os.getenv("LLM_PRICE_INPUT") and os.getenv("LLM_PRICE_OUTPUT"):
        return float(os.environ["LLM_PRICE_INPUT"]), float(os.environ["LLM_PRICE_OUTPUT"])
    if model in PRICES:
        return PRICES[model]
    if "gemini" in model and "flash-lite" in model:
        return PRICES["gemini-flash-lite"]
    if "gemini" in model and "flash" in model:
        return PRICES["gemini-flash"]
    return (0.0, 0.0)


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = price_for(model)
    return (input_tokens * pin + output_tokens * pout) / 1_000_000
