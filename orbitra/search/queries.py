"""queries.py — request bodies and rank fusion, as pure functions (LAB STEPS 2 and 3).

Pure functions return dicts: they are tested without a cluster, and the same dict is sent
by search() and by _msearch.
"""

from __future__ import annotations

from collections import defaultdict

# Never send the vectors back: 1536 floats per hit is pure network and JSON cost.
SOURCE_FIELDS = ["chunk_id", "source", "section", "text"]

# BM25 field boosts (lab 2: change these and measure), e.g. "section^2", "text.ids^3".
# Equal weights = the baseline. text.ids keeps identifiers such as ORB-9001 whole.
BM25_FIELDS = ["section", "text", "text.ids"]


def bm25_query(question: str, size: int) -> dict:
    """BM25 request body: `size` hits over section, text and text.ids, SOURCE_FIELDS only."""
    return {
        "size": size,
        "query": {"multi_match": {"query": question, "fields": BM25_FIELDS}},
        "_source": SOURCE_FIELDS,
    }


def knn_query(vector: list[float], k: int, num_candidates: int, filter: dict | None = None) -> dict:
    """Approximate kNN request body on `embedding`: k hits, SOURCE_FIELDS only.

    The filter goes INSIDE the knn clause (a pre-filter applied during the HNSW search), so it
    still returns k hits; a top-level post-filter would drop hits after the k were chosen.
    """
    knn: dict = {"field": "embedding", "query_vector": vector, "k": k, "num_candidates": num_candidates}
    if filter:
        knn["filter"] = filter
    return {"size": k, "knn": knn, "_source": SOURCE_FIELDS}


def rrf_fuse(ranked: dict[str, list[dict]], k: int = 60) -> list[dict]:
    """Reciprocal Rank Fusion: score(d) = sum over the lists of 1 / (k + rank(d)), rank from 1.

    `ranked` maps a retriever name ('bm25', 'vector') to its hits, best first. A hit is a dict
    with at least chunk_id and score. Ranks only: a BM25 score (unbounded) and a cosine score
    (0..1) cannot be added, their ranks can.
    """
    totals: defaultdict[str, float] = defaultdict(float)
    merged: dict[str, dict] = {}
    for hits in ranked.values():
        for rank, h in enumerate(hits, start=1):
            cid = h["chunk_id"]
            totals[cid] += 1.0 / (k + rank)
            if cid not in merged:  # copies only: the input dicts never change
                merged[cid] = {**h, "scores": dict(h.get("scores", {}))}
            else:
                merged[cid]["scores"].update(h.get("scores", {}))
    fused = []
    for cid, hit in merged.items():
        score = round(totals[cid], 6)
        hit["score"] = score
        hit["scores"]["rrf"] = score
        fused.append(hit)
    # Ties broken by chunk_id: same input, same order.
    return sorted(fused, key=lambda h: (-h["score"], h["chunk_id"]))


def hits_from_response(response: dict, name: str) -> list[dict]:
    """Elasticsearch hits -> plain dicts. An error inside an _msearch response is raised, not ignored."""
    if "error" in response:
        raise RuntimeError(f"{name} search failed: {response['error']}")
    return [
        {**h["_source"], "score": float(h["_score"]), "scores": {name: float(h["_score"])}}
        for h in response["hits"]["hits"]
    ]
