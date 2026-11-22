"""indexing.py — mapping, bulk loading, zero-downtime alias swap (LAB STEP 1).

Readers (the agent) only query the alias orbitra-<team>-chunks. Each ingestion builds a new
versioned index (…-chunks-v7), checks it, then moves the alias in ONE atomic call.
A failed ingestion never touches what the agent reads; a rollback is one alias move.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime, timezone  # noqa: F401 - used in TODO 1.2a

from .chunking import Chunk


class IngestError(RuntimeError):
    pass


def analysis_settings() -> dict:
    """'english' (stemming, stop words) for prose; 'identifier' keeps codes such as ORB-9001 whole."""
    return {
        "analyzer": {"identifier": {"type": "custom", "tokenizer": "identifier_tokenizer", "filter": ["lowercase"]}},
        "tokenizer": {"identifier_tokenizer": {"type": "pattern", "pattern": "[^\\w\\-]+"}},
    }


def index_settings(bulk_loading: bool = True) -> dict:
    return {
        "number_of_shards": 1,
        "number_of_replicas": 0,  # single-node lab cluster; >= 1 in production
        "refresh_interval": "-1" if bulk_loading else "1s",  # no refresh while loading
        "analysis": analysis_settings(),
    }


def build_mapping(dims: int | None, index_type: str = "int8_hnsw") -> dict:
    props: dict = {
        "chunk_id": {"type": "keyword"},
        "source": {"type": "keyword"},
        "title": {"type": "text", "analyzer": "english"},
        "section": {"type": "text", "analyzer": "english", "fields": {"raw": {"type": "keyword"}}},
        "content_hash": {"type": "keyword"},
        "embed_model": {"type": "keyword"},
        "ingested_at": {"type": "date"},
    }
    # TODO 1.1: map the two fields the search needs
    # props["text"]: the chunk text, searched as prose AND with error codes like ORB-9001 kept whole
    #   (the analyzers are defined in analysis_settings: which goes where?).
    # props["embedding"], only when dims is not None: the chunk vector, compared by cosine,
    #   with index_type written explicitly (VECTOR_INDEX_TYPE, int8_hnsw by default: part 03
    #   explains it). Never rely on the default index type: it changed between versions.
    raise NotImplementedError("TODO 1.1")
    return {"dynamic": "strict", "properties": props}  # strict: an unknown field is an error


def to_actions(index: str, chunks: list[Chunk], vectors: list[list[float]] | None, embed_model: str) -> Iterator[dict]:
    # TODO 1.2a: one bulk action per chunk
    # One bulk action per chunk, holding every field of the mapping and nothing else.
    # Re-running the ingestion must overwrite a chunk, never duplicate it.
    raise NotImplementedError("TODO 1.2a")


def bulk_index(es, actions) -> int:
    from elasticsearch import helpers  # noqa: F401 - used in TODO 1.2b

    # TODO 1.2b: send the actions and fail loudly on partial errors
    # Send the actions in batches. A bulk request can succeed while rejecting some documents:
    # if any is rejected, raise IngestError (the alias must not move). Return the count indexed.
    raise NotImplementedError("TODO 1.2b")


def swap_alias(es, alias: str, new_index: str) -> None:
    # TODO 1.3: move the alias to new_index in ONE update_aliases call
    # After the call, `alias` points to new_index only. Readers must never see the alias
    # missing or pointing to two indices, not even for a millisecond.
    raise NotImplementedError("TODO 1.3")


def versions(es, alias: str) -> list[str]:
    names = es.indices.get(index=f"{alias}-v*", allow_no_indices=True, expand_wildcards="open")
    return sorted(names, key=lambda n: int(re.search(r"-v(\d+)$", n).group(1)))


def ingest(es, chunks: list[Chunk], embedder, alias: str, keep: int = 2, log=print, index_type: str = "int8_hnsw") -> dict:
    if not chunks:
        raise IngestError("No chunk to index: check DOCS_DIR")
    existing = versions(es, alias)
    version = int(re.search(r"-v(\d+)$", existing[-1]).group(1)) + 1 if existing else 1
    index = f"{alias}-v{version}"
    dims = embedder.dims if embedder else None
    es.indices.create(index=index, settings=index_settings(True), mappings=build_mapping(dims, index_type))
    log(f"Created {index}")
    try:
        embedded = embedder.embed([c.embed_text for c in chunks]) if embedder else None
        vectors, tokens = (embedded.vectors, embedded.tokens) if embedded else (None, 0)
        n = bulk_index(es, to_actions(index, chunks, vectors, embedder.model if embedder else "none"))
        es.indices.put_settings(index=index, settings={"index": {"refresh_interval": "1s"}})
        es.indices.refresh(index=index)
        count = es.count(index=index)["count"]
        if n != len(chunks) or count != len(chunks):
            raise IngestError(f"expected {len(chunks)} documents, indexed {n}, counted {count}")
    except Exception:
        log(f"Ingestion failed: {index} kept for inspection, the alias was NOT moved")
        raise
    swap_alias(es, alias, index)
    live = {index}
    deleted = [name for name in versions(es, alias)[:-keep] if name not in live]
    for name in deleted:
        es.indices.delete(index=name)
    return {"index": index, "alias": alias, "chunks": len(chunks), "embed_tokens": tokens, "deleted": deleted}


def rollback(es, alias: str) -> str:
    live = list(es.indices.get_alias(name=alias))
    names = versions(es, alias)
    older = [n for n in names if n not in live and names.index(n) < names.index(live[0])]
    if not older:
        raise IngestError("no previous version to roll back to")
    swap_alias(es, alias, older[-1])
    return older[-1]
