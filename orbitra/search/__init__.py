"""Production retrieval for the Ops Copilot (session 6): Elasticsearch behind the same retrieve().

The agent and its tools do not change. `rag_search` still calls `rag_index.retrieve(query, k)`;
with RETRIEVAL_BACKEND=elasticsearch, that call is served by `orbitra.search.retrieve`:

    BM25 + kNN in one _msearch -> RRF fusion -> cross-encoder rerank -> not-found gate

and returns the same list of {source, section, text, score} dicts, or [] when no chunk is
relevant enough: rag_search then says it found nothing relevant, and the agent says
"Not found in the knowledge base."
"""

from __future__ import annotations


def retrieve(query: str, k: int = 3) -> list[dict]:
    from .retriever import get_retriever  # local import: the memory baseline needs no extra package

    return get_retriever().retrieve(query, k)
