"""smoke_test.py — your access to the lab cluster, in 30 seconds (PROVIDED).

    python -m orbitra.search.smoke_test

Connects, prints the version, creates a throw-away index under YOUR prefix, runs BM25, kNN
and _msearch, checks that you cannot write outside your prefix, then deletes the index.
"""

from __future__ import annotations

import sys
import uuid

from .es_client import cluster_info, make_es
from .settings import load_settings


def main() -> int:
    s = load_settings()
    es = make_es(s)
    try:
        print("Cluster:", cluster_info(es))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL connection: {exc}\nCheck ES_URL, ES_CA_CERTS, ES_USERNAME/ES_PASSWORD in .env", file=sys.stderr)
        return 1
    index = f"orbitra-{s.team}-smoke-{uuid.uuid4().hex[:6]}"
    vec = {"type": "dense_vector", "dims": 3, "similarity": "cosine", "index_options": {"type": "hnsw"}}
    try:
        es.indices.create(index=index, mappings={"properties": {"text": {"type": "text"}, "vec": vec}})
        es.index(index=index, id="1", document={"text": "payments runbook", "vec": [1, 0, 0]}, refresh=True)
        es.index(index=index, id="2", document={"text": "on-call policy", "vec": [0, 1, 0]}, refresh=True)
        print("OK   BM25", [h["_id"] for h in es.search(index=index, query={"match": {"text": "runbook"}})["hits"]["hits"]])
        knn = {"field": "vec", "query_vector": [0.9, 0.1, 0], "k": 1, "num_candidates": 10}
        print("OK   kNN ", [h["_id"] for h in es.search(index=index, knn=knn)["hits"]["hits"]])
        ms = es.msearch(searches=[{"index": index}, {"query": {"match": {"text": "policy"}}}, {"index": index}, {"knn": knn}])
        print("OK   _msearch", len(ms["responses"]), "responses")
        outside = f"someone-else-{uuid.uuid4().hex[:6]}"
        try:
            es.indices.create(index=outside)
            es.indices.delete(index=outside)
            print("WARN you can write OUTSIDE your prefix: tell the teacher")
        except Exception:  # noqa: BLE001
            print("OK   writing outside orbitra-" + s.team + "-* is refused (least privilege)")
    finally:
        es.indices.delete(index=index, ignore_unavailable=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
