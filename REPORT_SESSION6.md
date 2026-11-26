# Session 6 — working notes

Short notes for your final presentation, 2 minutes at the end of each lab. Nothing to hand in.
Numbers come from `python -m orbitra.search.evaluate` or Kibana, never from memory.

Team: ______ · Elasticsearch version (smoke test): ______

For every lab: **your prompt**, **what Claude got wrong or proposed that you refused**, **your
decision and why**.

## Lab 1 — Index
Prompt: "In orbitra/search/indexing.py, implement TODO 1.1 to 1.3. The tests in tests/test_search_indexing.py are the specification: do not edit them. The vector index type comes from the index_type argument. Keep "dynamic": "strict". Plan first, then implement, then run the tests." (the example prompt from the guide)
Refused / corrected: Plan accepted (only indexing.py, no test touched). Corrected: the first bulk_index sent all 76 chunks in one ~2 MB request, which timed out (10 s) on a slow network. Fix in a separate commit: batches of 50 docs / 1 MB, 60 s timeout for bulk only. The failed run never moved the alias. The two half-loaded indices (0 docs) were checked and deleted so they could not become rollback targets.
Decision — versions kept behind the alias (INDEX_KEEP_VERSIONS): 3 · why: each version is 660.9 KB for 76 chunks (measured with GET _cat/indices), so one extra copy costs < 1 MB. With 2, a rollback followed by a new ingest deletes the good version and keeps the one I rolled back from; with 3 the good version survives.
Second ingestion: embedding tokens billed = 0 · why: the embedding cache (data/embeddings-cache.jsonl) stores each vector by model, dimensions and text hash; the texts did not change, so every vector was reused and the model was not called.

## Lab 2 — BM25
Prompt: ______
Refused / corrected: ______

| weights tried | hit@1 | recall@5 | exact identifier | paraphrase | p95_ms |
|---|---|---|---|---|---|
| memory (baseline) | 0.63 | 0.84 | 0.67 | 0.50 | |
| | | | | | |
| | | | | | |

Decision — weights kept: ______ · why: ______
Q11 moves because ______ ; Q9 does not because ______

## Lab 3 — Vectors and hybrid
Prompt: ______
Refused / corrected: ______

| mode | hit@1 | recall@5 | exact identifier | paraphrase | p95_ms |
|---|---|---|---|---|---|
| bm25 | | | | | |
| vector | | | | | |
| hybrid | | | | | |

Decision — VECTOR_INDEX_TYPE = ______ (measured after re-ingestion: ______) · SEARCH_RRF_K = ____ · why: ______

## Lab 4 — Rerank and "not found"
Prompt: ______
Refused / corrected: ______
Decision — GATE_THRESHOLD = ____ · the error we avoid first: ______ · why: ______

## Lab 5 — Telemetry
Prompt: ______
Refused / corrected: ______
Decision — fields added beyond the contract: ______ · never sent, and why: ______
Dashboard — indicator 1: ______ tells an on-call team that ______
Dashboard — indicator 2: ______ tells ______
