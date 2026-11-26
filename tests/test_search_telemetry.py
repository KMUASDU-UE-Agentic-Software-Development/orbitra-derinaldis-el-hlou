"""Lab 5 — telemetry: one trace document per agent run, sent to the team's data stream."""

from __future__ import annotations

import json
from types import SimpleNamespace

from orbitra.search.settings import load_settings
from orbitra.search.telemetry import CONTRACT, Observation, emit, observed, trace_document
from orbitra.search.tracing import RunTrace, SearchRecord
from tests.search_fakes import FakeES

PY_TYPES = {"keyword": str, "date": str, "float": (int, float), "double": (int, float),
            "integer": int, "long": int, "boolean": bool}


def settings(**kw):
    return load_settings(team="t01", es_password="s3cr3t-pw", es_api_key="k3y-123", price_chat_in=0.4,
                         price_chat_out=1.6, price_embed=0.02, **kw)


def fake_result(answer="Rotate the key.", requests=3, tin=1000, tout=200):
    usage = SimpleNamespace(requests=requests, input_tokens=tin, output_tokens=tout)
    return SimpleNamespace(final_output=answer, context_wrapper=SimpleNamespace(usage=usage))


def a_run():
    run = RunTrace()
    run.searches.append(SearchRecord(query="ORB-9001", mode="hybrid_rerank", spans_ms={"embed": 40.0, "es.msearch": 12.5},
                                     embed_tokens=7, top_score=3.2, gate_open=True, sources=["runbook-database.md"]))
    run.searches.append(SearchRecord(query="parental leave", mode="hybrid_rerank", spans_ms={"es.msearch": 10.0},
                                     embed_tokens=5, top_score=-4.0, gate_open=False, sources=[]))
    return run


def test_trace_document_follows_the_contract():
    doc = trace_document(Observation("We get ORB-9001 alerts", fake_result(), 1234.5), a_run(), settings())
    for field, kind in CONTRACT.items():
        assert field in doc, field
        if field == "sources":
            assert isinstance(doc[field], list) and all(isinstance(x, str) for x in doc[field])
        else:
            assert isinstance(doc[field], PY_TYPES[kind]) and not (kind != "boolean" and isinstance(doc[field], bool)), field
    assert doc["team"] == "t01" and doc["status"] == "ok"
    assert doc["model_calls"] == 3 and doc["embed_tokens"] == 12 and doc["searches"] == 2
    assert doc["gate_closed"] == 1 and doc["sources"] == ["runbook-database.md"]
    assert abs(doc["retrieval_ms"] - 62.5) < 1e-6
    assert abs(doc["cost_usd"] - (1000 * 0.4 + 200 * 1.6 + 12 * 0.02) / 1e6) < 1e-12  # every turn


def test_trace_document_flags_not_found_and_max_turns():
    nf = trace_document(Observation("q", fake_result("Not found in the knowledge base."), 1.0), RunTrace(), settings())
    assert nf["not_found"] is True and nf["searches"] == 0
    stopped = trace_document(Observation("q", None, 1.0), RunTrace(), settings())
    assert stopped["status"] == "max_turns_exceeded" and stopped["model_calls"] == 0


def test_trace_document_never_leaks_credentials():
    text = json.dumps(trace_document(Observation("q", fake_result(), 1.0), a_run(), settings()))
    assert "s3cr3t-pw" not in text and "k3y-123" not in text


def test_emit_creates_in_the_team_data_stream():
    es = FakeES()
    assert emit({"team": "t01"}, settings(), es=es) is True
    assert es.indexed == [("orbitra-t01-traces", "create", {"team": "t01"})]


def test_emit_never_raises():
    class Down(FakeES):
        def index(self, *a, **kw):
            raise ConnectionError("cluster unreachable")

    assert emit({"team": "t01"}, settings(), es=Down()) is False


def test_observed_measures_and_sends_nothing_when_telemetry_is_off(monkeypatch):
    monkeypatch.setenv("TELEMETRY", "none")
    with observed("question") as obs:
        obs.result = fake_result()
    assert obs.latency_ms >= 0 and obs.result is not None
