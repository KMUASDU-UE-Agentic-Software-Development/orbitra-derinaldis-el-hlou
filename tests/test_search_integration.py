"""Against a real cluster, only when ES_INTEGRATION=1 (lab cluster or docker compose).

    ES_INTEGRATION=1 pytest tests/test_search_integration.py -p no:cacheprovider

The offline guard of conftest.py is lifted for this file only (it is the point of the test).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import replace

import pytest

pytestmark = pytest.mark.skipif(os.getenv("ES_INTEGRATION") != "1", reason="set ES_INTEGRATION=1")


@pytest.fixture(autouse=True)
def no_network():  # overrides the guard of conftest.py: this test talks to Elasticsearch
    yield


def test_ingest_search_rollback_on_a_real_cluster():
    from orbitra.search.chunking import load_corpus
    from orbitra.search.embeddings import FakeEmbedder
    from orbitra.search.es_client import make_es
    from orbitra.search.indexing import ingest, rollback, versions
    from orbitra.search.retriever import Retriever
    from orbitra.search.settings import load_settings

    base = load_settings()
    s = replace(base, team=f"{base.team}-it{uuid.uuid4().hex[:4]}", mode="hybrid")
    es, embedder = make_es(s), FakeEmbedder(32)
    try:
        first = ingest(es, load_corpus(s.docs_dir), embedder, s.alias, log=lambda _: None)
        second = ingest(es, load_corpus(s.docs_dir), embedder, s.alias, log=lambda _: None)
        assert list(es.indices.get_alias(name=s.alias)) == [second["index"]]
        hits = Retriever(replace(s, mode="bm25"), es, embedder).retrieve("What does ORB-9001 mean?", 3)
        assert hits[0]["source"] == "runbook-database.md"
        assert rollback(es, s.alias) == first["index"]
    finally:
        for name in versions(es, s.alias):
            es.indices.delete(index=name)
