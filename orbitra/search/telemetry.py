"""telemetry.py — one trace document per agent run, sent to Elasticsearch (LAB STEP 5).

Every call to the agent (ask(), so the CLI, the chat and POST /ask) runs inside observed():
it collects what retrieval did, times the run, then builds ONE trace document and sends it to
the team's data stream orbitra-<team>-traces. Kibana reads that data stream: latency, cost,
"not found" rate, which documents answer, per team and over time.

Telemetry is best effort: it must never slow down or break an answer. Off by default
(TELEMETRY=none, and always in the offline tests).

The CONTRACT below is what every team sends and what the shared dashboard reads. Teams may
add fields of their own; what they leave out (secrets, personal data) is their decision.
"""

from __future__ import annotations

import hashlib
import logging
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache

from .cost import QuestionUsage, cost_usd
from .notfound import is_not_found
from .settings import Settings, load_settings
from .tracing import RunTrace, collect, current_run

log = logging.getLogger(__name__)

# field -> type, as in the index template of the data stream (teacher/session6/create_es_accounts.py)
CONTRACT = {
    "@timestamp": "date",
    "team": "keyword",
    "mode": "keyword",  # memory | bm25 | vector | hybrid | hybrid_rerank
    "status": "keyword",  # ok | max_turns_exceeded
    "latency_ms": "float",  # the whole agent run
    "model_calls": "integer",
    "input_tokens": "long",
    "output_tokens": "long",
    "embed_tokens": "long",
    "cost_usd": "double",
    "searches": "integer",  # rag_search calls in this run
    "retrieval_ms": "float",  # sum of the retrieval spans of the run
    "gate_closed": "integer",  # searches whose gate returned nothing
    "not_found": "boolean",  # the agent answered "Not found in the knowledge base."
    "sources": "keyword",  # documents retrieved, a list
}


@dataclass
class Observation:
    """Filled by ask() while the run is in progress."""

    question: str
    result: object = None  # the SDK RunResult, or None when max_turns was exceeded
    latency_ms: float = 0.0


def trace_document(obs: Observation, run: RunTrace, s: Settings) -> dict:
    """The trace document of ONE agent run."""
    # Built from an explicit allow-list: nothing from Settings but team, mode and prices, so
    # credentials cannot leak. The question (and the search queries, which often repeat it) may
    # hold personal or incident data: only its sha256 fingerprint and its length leave the process.
    result = obs.result
    usage = getattr(getattr(result, "context_wrapper", None), "usage", None)
    q_usage = QuestionUsage(
        model_calls=int(getattr(usage, "requests", 0) or 0),
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        embed_tokens=int(run.embed_tokens),
    )

    sources: list[str] = []
    for record in run.searches:
        for src in record.sources:
            if src not in sources:
                sources.append(str(src))

    question = obs.question or ""
    return {
        "@timestamp": datetime.now(timezone.utc).isoformat(),
        "team": str(s.team),
        "mode": str(s.mode),
        "status": "ok" if result is not None else "max_turns_exceeded",
        "latency_ms": round(float(obs.latency_ms), 1),
        "model_calls": q_usage.model_calls,
        "input_tokens": q_usage.input_tokens,
        "output_tokens": q_usage.output_tokens,
        "embed_tokens": q_usage.embed_tokens,
        "cost_usd": float(cost_usd(q_usage, s.price_chat_in, s.price_chat_out, s.price_embed)),
        "searches": len(run.searches),
        "retrieval_ms": float(sum(sum(r.spans_ms.values()) for r in run.searches)),
        "gate_closed": sum(1 for r in run.searches if r.gate_open is False),
        "not_found": bool(result is not None and is_not_found(getattr(result, "final_output", None))),
        "sources": sources,
        "question_sha256": hashlib.sha256(question.encode("utf-8")).hexdigest(),
        "question_chars": len(question),
    }


@lru_cache(maxsize=1)
def _client():
    from .es_client import make_es

    return make_es(load_settings())


def emit(doc: dict, s: Settings, es=None) -> bool:
    """Send one trace document to the team's data stream. Returns True if it was stored."""
    try:
        es = es if es is not None else _client()
        # data streams only accept op_type=create; max_retries=0 so the shared client's
        # retry_on_timeout cannot turn the 2 s budget into ~8 s
        es.options(request_timeout=2.0, max_retries=0).index(
            index=s.traces_stream, document=doc, op_type="create"
        )
        return True
    except Exception as exc:  # noqa: BLE001 - telemetry must never break an answer
        log.warning("telemetry: could not send trace to %s: %s", s.traces_stream, exc)
        return False


@contextmanager
def observed(question):
    """with observed(question) as obs: obs.result = await Runner.run(...)   (used by ask()).

    Reuses the collector of an enclosing run (evaluate.py opens one), else opens its own.
    """
    s = load_settings()
    outer = current_run()
    with nullcontext(outer) if outer is not None else collect() as run:
        obs = Observation(question=question if isinstance(question, str) else str(question[-1].get("content", "")))
        start = time.perf_counter()
        try:
            yield obs
        finally:
            obs.latency_ms = (time.perf_counter() - start) * 1000
            if s.telemetry == "elasticsearch":
                try:
                    emit(trace_document(obs, run, s), s)
                except Exception as exc:  # noqa: BLE001 - never break an answer
                    log.warning("telemetry failed: %s", exc)
