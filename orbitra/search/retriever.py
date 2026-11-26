"""retriever.py — the production pipeline behind retrieve() (LAB STEPS 3 and 4).

    question ─┬─ BM25 (inverted index) ─┐
              └─ embed → kNN (HNSW) ────┴─ one _msearch → RRF → rerank (cross-encoder) → gate → top k

SEARCH_MODE picks how far the pipeline goes: bm25 | vector | hybrid | hybrid_rerank.
Degraded mode: if the embedding call fails at query time (proxy down), the hybrid modes fall
back to BM25 (+ rerank) and the trace says so, instead of failing the question.
"""

from __future__ import annotations

from collections import OrderedDict
from functools import lru_cache

from .queries import bm25_query, hits_from_response, knn_query, rrf_fuse
from .settings import Settings, load_settings
from .tracing import SearchRecord, new_record


def gate(hits: list[dict], threshold: float) -> tuple[bool, float | None]:
    """The not-found gate. Returns (open, score). Closed = retrieve() returns no chunk.

    Only a CALIBRATED score can decide: the rerank score if the reranker ran, else the best
    cosine score of the kNN retriever. A BM25 score has no absolute meaning (it grows with the
    number of query terms): with BM25 alone the gate stays open.
    """
    # YOUR DECISION (lab 4): the threshold value (GATE_THRESHOLD), chosen with --calibrate.
    if not hits:
        return False, None
    for name in ("rerank", "vector"):  # calibrated scores only, rerank first; never bm25 / rrf
        values = [h["scores"][name] for h in hits if name in h.get("scores", {})]
        if values:
            score = max(values)
            return score >= threshold, score
    return True, None  # BM25 alone: the gate cannot judge, so it does not block


class Retriever:
    def __init__(self, settings: Settings, es=None, embedder=None, reranker=None, cache_size: int = 512):
        self.s = settings
        self.es = es
        self.embedder = embedder
        self.reranker = reranker
        self._query_vectors: OrderedDict[str, list[float]] = OrderedDict()
        self._cache_size = cache_size

    # -- embedding the question (cached: identical questions are frequent in production) ---------
    def _embed(self, question: str, record: SearchRecord) -> list[float] | None:
        if self.embedder is None:
            return None
        key = question.strip().lower()
        if key in self._query_vectors:
            self._query_vectors.move_to_end(key)
            return self._query_vectors[key]
        try:
            with record.span("embed"):
                result = self.embedder.embed([question])
        except Exception:  # noqa: BLE001 - degraded mode: keep answering with BM25
            record.mode += "+degraded"
            return None
        record.embed_tokens += result.tokens
        self._query_vectors[key] = result.vectors[0]
        if len(self._query_vectors) > self._cache_size:
            self._query_vectors.popitem(last=False)
        return result.vectors[0]

    def _search(self, body: dict, record: SearchRecord, span: str, name: str) -> list[dict]:
        with record.span(span):
            response = self.es.search(index=self.s.alias, **body)
        return hits_from_response(response, name)

    def candidates(self, question: str, size: int, record: SearchRecord) -> list[dict]:
        mode = self.s.mode
        if mode == "bm25":
            return self._search(bm25_query(question, size), record, "es.bm25", "bm25")
        vector = self._embed(question, record)
        if vector is None:  # no embedder, or degraded mode
            return self._search(bm25_query(question, size), record, "es.bm25", "bm25")
        if mode == "vector":
            return self._search(knn_query(vector, size, self.s.num_candidates), record, "es.knn", "vector")
        # hybrid: BM25 and kNN in ONE _msearch round trip, then RRF
        searches = [
            {"index": self.s.alias}, bm25_query(question, size),
            {"index": self.s.alias}, knn_query(vector, size, self.s.num_candidates),
        ]
        with record.span("es.msearch"):
            response = self.es.msearch(searches=searches)
        bm25_resp, knn_resp = response["responses"]
        # hits_from_response raises if one of the two searches failed inside the _msearch.
        ranked = {"bm25": hits_from_response(bm25_resp, "bm25"), "vector": hits_from_response(knn_resp, "vector")}
        with record.span("fusion"):
            fused = rrf_fuse(ranked, k=self.s.rrf_k)
        return fused[:size]

    def retrieve(self, question: str, k: int = 3) -> list[dict]:
        record = new_record(question, self.s.mode)
        use_rerank = self.s.mode == "hybrid_rerank" and self.reranker is not None
        hits = self.candidates(question, self.s.candidates if use_rerank else k, record)
        if use_rerank:
            with record.span("rerank"):
                hits = self.reranker.rerank(question, hits, k)
        hits = hits[:k]
        is_open, score = gate(hits, self.s.gate_threshold)
        record.top_score = None if score is None else round(score, 4)
        record.gate_open = is_open
        record.sources = [h["source"] for h in hits] if is_open else []
        if not is_open:
            return []
        # Same shape as the in-memory baseline: rag_search and the agent do not change.
        return [{"source": h["source"], "section": h["section"], "text": h["text"], "score": h["score"]} for h in hits]


@lru_cache(maxsize=1)
def get_retriever() -> Retriever:
    """The retriever used by rag_search (built once per process)."""
    from .embeddings import make_embedder
    from .es_client import make_es

    settings = load_settings()
    reranker = None
    if settings.mode == "hybrid_rerank":
        from .rerank import CrossEncoderReranker

        reranker = CrossEncoderReranker(settings.rerank_model)
    return Retriever(settings, make_es(settings), make_embedder(settings), reranker)
