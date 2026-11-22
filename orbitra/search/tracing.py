"""tracing.py — what happened inside retrieval, per agent run (PROVIDED).

The agent may call rag_search several times for one question. Each call adds one record
(mode, spans in ms, top scores, gate decision, embedding tokens) to the collector of the
current run. evaluate.py opens a collector around each question and writes its records into
the JSONL trace line of that question, next to the agent's own usage.

Same idea as an OpenTelemetry span tree, without a collector to install.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

_current: ContextVar[RunTrace | None] = ContextVar("orbitra_search_trace", default=None)


@dataclass
class SearchRecord:
    query: str
    mode: str
    spans_ms: dict[str, float] = field(default_factory=dict)
    embed_tokens: int = 0
    top_score: float | None = None
    gate_open: bool | None = None
    sources: list[str] = field(default_factory=list)

    @contextmanager
    def span(self, name: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            self.spans_ms[name] = round(self.spans_ms.get(name, 0.0) + (time.perf_counter() - start) * 1000, 1)


@dataclass
class RunTrace:
    searches: list[SearchRecord] = field(default_factory=list)

    @property
    def embed_tokens(self) -> int:
        return sum(s.embed_tokens for s in self.searches)

    def as_list(self) -> list[dict]:
        return [s.__dict__ for s in self.searches]


@contextmanager
def collect():
    """with collect() as run: ... every retrieve() inside the block is recorded in run."""
    run = RunTrace()
    token = _current.set(run)
    try:
        yield run
    finally:
        _current.reset(token)


def current_run() -> RunTrace | None:
    """The collector of the run in progress, if any (used by telemetry.observed)."""
    return _current.get()


def new_record(query: str, mode: str) -> SearchRecord:
    record = SearchRecord(query=query, mode=mode)
    run = _current.get()
    if run is not None:
        run.searches.append(record)
    return record
