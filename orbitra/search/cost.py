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
    # TODO 5.1: the cost of one question, all turns included
    # Prices are USD per 1M tokens. Every turn of the run counts, and the embeddings too.
    # Rounded to 8 decimals: we sum thousands of them.
    raise NotImplementedError("TODO 5.1")


def per_thousand(costs: list[float]) -> float:
    return round(1000 * sum(costs) / len(costs), 4) if costs else 0.0
