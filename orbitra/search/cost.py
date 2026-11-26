"""cost.py — the price of one question (LAB STEP 5).

An agent makes SEVERAL model calls per question (one per turn). The SDK sums them in
result.context_wrapper.usage (requests, input_tokens, output_tokens). Retrieval adds the
embedding tokens of every query rag_search embedded (tracing.RunTrace.embed_tokens).
The reranker runs on your CPU: no token cost, but it shows in latency.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class QuestionUsage:
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    embed_tokens: int = 0


def cost_usd(usage: QuestionUsage, price_in: float, price_out: float, price_embed: float) -> float:
    """Prices are USD per 1M tokens."""
    # input/output tokens are already summed over every turn of the run by the SDK
    total = (
        usage.input_tokens * price_in
        + usage.output_tokens * price_out
        + usage.embed_tokens * price_embed
    )
    return round(total / 1_000_000, 8)


def per_thousand(costs: list[float]) -> float:
    return round(1000 * sum(costs) / len(costs), 4) if costs else 0.0
