"""Session 6, lab steps 2 to 4: query bodies, RRF, hybrid in one round trip, rerank, gate."""

from __future__ import annotations

from dataclasses import replace

from orbitra.search.embeddings import FakeEmbedder
from orbitra.search.queries import bm25_query, knn_query, rrf_fuse
from orbitra.search.rerank import FakeReranker
from orbitra.search.retriever import Retriever, gate
from orbitra.search.settings import load_settings
from orbitra.search.tracing import collect
from tests.search_fakes import FakeES, es_hit


def hit(cid, name="bm25", score=1.0):
    return {"chunk_id": cid, "source": f"{cid}.md", "section": "S", "text": "t", "score": score, "scores": {name: score}}


def settings(mode="hybrid", threshold=0.0):
    return replace(load_settings(), mode=mode, gate_threshold=threshold, team="t", embed_provider="proxy")


# --- step 2 -------------------------------------------------------------------------------------
def test_bm25_searches_identifiers_and_never_returns_vectors():
    body = bm25_query("What does ORB-9001 mean?", 5)
    fields = body["query"]["multi_match"]["fields"]
    assert body["size"] == 5
    assert any(f.startswith("text.ids") for f in fields)
    assert "embedding" not in body["_source"]


# --- step 3 -------------------------------------------------------------------------------------
def test_knn_filter_is_a_prefilter_inside_the_knn_clause():
    body = knn_query([0.1, 0.2], k=5, num_candidates=50, filter={"term": {"source": "a.md"}})
    assert body["knn"]["filter"] == {"term": {"source": "a.md"}}
    assert body["knn"]["k"] == 5 and body["knn"]["num_candidates"] == 50
    assert "query" not in body


def test_rrf_formula():
    fused = rrf_fuse({"bm25": [hit("a"), hit("b")], "vector": [hit("c", "vector"), hit("x", "vector"), hit("a", "vector")]})
    a = next(h for h in fused if h["chunk_id"] == "a")
    assert abs(a["score"] - round(1 / 61 + 1 / 63, 6)) < 1e-9


def test_rrf_rewards_agreement_and_keeps_both_scores():
    fused = rrf_fuse({"bm25": [hit("a"), hit("b")], "vector": [hit("c", "vector"), hit("b", "vector")]})
    assert fused[0]["chunk_id"] == "b"
    assert {"bm25", "vector", "rrf"} <= set(fused[0]["scores"])


def test_rrf_is_deterministic_and_does_not_mutate_inputs():
    original = hit("b")
    fused = rrf_fuse({"bm25": [original], "vector": [hit("a", "vector")]})
    assert [h["chunk_id"] for h in fused] == ["a", "b"]
    assert original["scores"] == {"bm25": 1.0}


def test_hybrid_is_one_msearch_round_trip():
    es = FakeES(bm25_hits=[es_hit("a", "a.md", 7.0), es_hit("b", "b.md", 5.0)],
                knn_hits=[es_hit("b", "b.md", 0.9), es_hit("c", "c.md", 0.8)])
    r = Retriever(settings("hybrid"), es, FakeEmbedder())
    with collect() as run:
        out = r.retrieve("question", k=3)
    assert es.calls == ["msearch"]
    assert out[0]["source"] == "b.md"
    assert set(out[0]) == {"source", "section", "text", "score"}  # the session-4 shape
    assert run.searches[0].spans_ms.keys() >= {"embed", "es.msearch", "fusion"}
    assert run.embed_tokens > 0


def test_question_embeddings_are_cached():
    es = FakeES(knn_hits=[es_hit("a", "a.md", 0.9)])
    r = Retriever(settings("vector"), es, FakeEmbedder())
    with collect() as run:
        r.retrieve("Same question")
        r.retrieve("same question ")
    assert run.searches[0].embed_tokens > 0 and run.searches[1].embed_tokens == 0


def test_degraded_mode_falls_back_to_bm25_when_embeddings_fail():
    class Down:
        model, dims = "down", 8

        def embed(self, texts):
            raise ConnectionError("proxy down")

    es = FakeES(bm25_hits=[es_hit("a", "a.md", 3.0)])
    with collect() as run:
        out = Retriever(settings("hybrid"), es, Down()).retrieve("q")
    assert out and es.calls == ["search"]
    assert run.searches[0].mode == "hybrid+degraded"


# --- step 4 -------------------------------------------------------------------------------------
def test_gate_uses_the_rerank_score_first():
    assert gate([{**hit("a"), "scores": {"vector": 0.95, "rerank": -2.0}}], 0.0) == (False, -2.0)


def test_gate_stays_open_without_a_calibrated_score():
    assert gate([hit("a", "bm25", 12.0)], threshold=100.0) == (True, None)
    assert gate([], 0.0) == (False, None)


def test_closed_gate_returns_nothing_so_rag_search_says_not_found():
    hits = [es_hit("a", "a.md", 3.0, text="on-call rotation policy")]
    r = Retriever(settings("hybrid_rerank", threshold=0.5), FakeES(hits, hits), FakeEmbedder(), FakeReranker())
    with collect() as run:
        assert r.retrieve("parental leave duration?") == []
    assert run.searches[0].gate_open is False


def test_open_gate_returns_reranked_passages():
    hits = [es_hit("a", "a.md", 3.0, text="primary engineer acknowledges SEV-1 within 5 minutes")]
    r = Retriever(settings("hybrid_rerank", threshold=0.3), FakeES(hits, hits), FakeEmbedder(), FakeReranker())
    out = r.retrieve("When does the primary engineer acknowledge a SEV-1?")
    assert out and out[0]["source"] == "a.md"
