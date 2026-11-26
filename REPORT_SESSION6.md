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
Prompt: "In orbitra/search/queries.py, implement TODO 2.1: the BM25 query. It searches section, text and text.ids, and never returns the embedding field. The tests in tests/test_search_retrieval.py are the specification: do not edit them. Implement only TODO 2.1. Tell me where the field boosts are set, so I can change them and measure. Plan first, then implement, then run pytest tests/test_search_retrieval.py -k bm25."
Refused / corrected: Plan accepted (only bm25_query + a BM25_FIELDS constant; _source = SOURCE_FIELDS, so no embedding). -k bm25 also selects the degraded-mode test, which depends on TODO 4.2: expected failure until lab 4, left untouched. Applied the teacher's fix in evaluate.py (try/except NotImplementedError around the gate) so the eval runs before lab 4. Refused Claude's offer to change the mapping (section.ids sub-field, stop filter): outside TODO 2.1.

| weights tried | hit@1 | recall@5 | exact identifier | paraphrase | p95_ms |
|---|---|---|---|---|---|
| memory (baseline) | 0.63 | 0.84 | 0.67 | 0.50 | 0.9 |
| bm25 section, text, text.ids (1/1/1) | 0.47 | 0.89 | 0.67 | 0.75 | 236.9 |
| bm25 section^2, text, text.ids^2 | 0.47 | 0.87 | 0.67 | 0.75 | n/r |
| bm25 section, text, text.ids^3 | 0.47 | 0.82 | 0.33 | n/r | n/r |

Decision — weights kept: equal (section, text, text.ids) · why: no setting improved hit@1 (0.47). section^2 + ids^2 lowered multi-document recall@5 from 1.0 to 0.88. ids^3 halved exact-identifier recall@5 (0.67 → 0.33): the identifier analyzer has no stop-word filter, so boosting text.ids also boosts filler words ("we", "the", "what") and wrong chunks climb. Equal weights are the best measured setting. Latency (~125–135 ms p50) is mostly the network round trip. Possible fixes (outside TODO 2.1, need a re-ingest): a section.ids sub-field, or a stop filter on the identifier analyzer.
Q11 moves because Elasticsearch also searches the section heading, where ORB-9001 appears ("## Error ORB-9001 — Replication lag") and matches the question's tokens (orb, 9001, database): runbook-database.md goes from outside the top 5 (memory) to rank 4 (bm25). It stays at rank 4 because the code is only in the heading, which has no ids sub-field, so the exact code is never matched as a whole ; Q9 does not because it is a paraphrase ("ship code", "winter holidays") with no word in common with the right section ("deployment", "December"): lexical BM25 scores it ~0 whatever the weights. That needs vector search (lab 3).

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
