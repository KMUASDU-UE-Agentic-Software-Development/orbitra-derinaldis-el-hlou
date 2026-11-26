"""queries.py — request bodies and rank fusion, as pure functions (LAB STEPS 2 and 3).

Pure functions return dicts: they are tested without a cluster, and the same dict is sent
by search() and by _msearch.
"""

from __future__ import annotations

from collections import defaultdict  # noqa: F401 - used in TODO 3.2

# Never send the vectors back: 1536 floats per hit is pure network and JSON cost.
SOURCE_FIELDS = ["chunk_id", "source", "section", "text"]


def bm25_query(question: str, size: int) -> dict:
    # TODO 2.1: the BM25 request body
    # A BM25 request of `size` hits over the section, the text and its identifier sub-field,
    # returning SOURCE_FIELDS only (never the vectors).
    # YOUR DECISION: the weight of each field. Measure your choice (lab 2) and keep the numbers.
    raise NotImplementedError("TODO 2.1")


def knn_query(vector: list[float], k: int, num_candidates: int, filter: dict | None = None) -> dict:
    # TODO 3.1: the approximate kNN request body
    # An approximate kNN request on the embedding field, returning k hits and SOURCE_FIELDS only.
    # An optional filter must restrict the search WITHOUT returning fewer than k hits.
    raise NotImplementedError("TODO 3.1")


def rrf_fuse(ranked: dict[str, list[dict]], k: int = 60) -> list[dict]:
    """Reciprocal Rank Fusion: score(d) = sum over the lists of 1 / (k + rank(d)), rank from 1.

    `ranked` maps a retriever name ('bm25', 'vector') to its hits, best first. A hit is a dict
    with at least chunk_id and score. Ranks only: a BM25 score (unbounded) and a cosine score
    (0..1) cannot be added, their ranks can.
    """
    # TODO 3.2: implement RRF
    # Reciprocal Rank Fusion (see the docstring). One entry per chunk, keeping each retriever's
    # raw score in hit["scores"]; the fused score in hit["score"] and hit["scores"]["rrf"].
    # Deterministic order. The input dicts must not change.
    raise NotImplementedError("TODO 3.2")


def hits_from_response(response: dict, name: str) -> list[dict]:
    """Elasticsearch hits -> plain dicts. An error inside an _msearch response is raised, not ignored."""
    if "error" in response:
        raise RuntimeError(f"{name} search failed: {response['error']}")
    return [
        {**h["_source"], "score": float(h["_score"]), "scores": {name: float(h["_score"])}}
        for h in response["hits"]["hits"]
    ]
