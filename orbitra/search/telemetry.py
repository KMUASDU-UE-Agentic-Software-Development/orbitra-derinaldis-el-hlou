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

import hashlib  # noqa: F401 - used in TODO 5.2
import logging
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone  # noqa: F401 - used in TODO 5.2
from functools import lru_cache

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
    # TODO 5.2: build the trace document of one run
    # It must hold every field of CONTRACT, with the type it announces (see tests/test_search_telemetry.py).
    # The usage of the run sums ALL its model calls; the retrieval records are in `run`.
    # Your decision: what else is useful to an on-call team or a cost owner, and what must NEVER
    # leave the process (credentials, and maybe the question itself: it may hold personal or
    # incident data). Write your choice and its reason in REPORT_SESSION6.md.
    raise NotImplementedError("TODO 5.2")


@lru_cache(maxsize=1)
def _client():
    from .es_client import make_es

    return make_es(load_settings())


def emit(doc: dict, s: Settings, es=None) -> bool:
    """Send one trace document to the team's data stream. Returns True if it was stored."""
    es = es if es is not None else _client()
    # TODO 5.3: send the document, best effort
    # A data stream only accepts the "create" operation, on the data stream's name (s.traces_stream).
    # Telemetry must never break or slow down an answer: a short timeout, and any error is
    # logged as a warning and swallowed (return False), never raised.
    raise NotImplementedError("TODO 5.3")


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
