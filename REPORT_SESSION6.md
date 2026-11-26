# Session 6 — working notes

Short notes for your final presentation, 2 minutes at the end of each lab. Nothing to hand in.
Numbers come from `python -m orbitra.search.evaluate` or Kibana, never from memory.

Team: t15 · Elasticsearch version (smoke test): 9.5.6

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
Prompt: "In orbitra/search/queries.py and retriever.py, implement TODO 3.1 (kNN request), 3.2 (Reciprocal Rank Fusion) and 3.3 (hybrid: both searches in one _msearch round trip, then fusion in Python). The tests are the specification: do not edit them. Plan first, then implement, then run pytest."
Refused / corrected: Claude found that the environment loaded SEARCH_RRF_K = 100, not the code default 60 (checked without reading .env). Re-ran hybrid with 60 to compare. One eval run crashed on a connection timeout to the cluster (network, not code): re-run after changing network.

| mode | hit@1 | recall@5 | exact identifier | paraphrase | p95_ms |
|---|---|---|---|---|---|
| bm25 | 0.47 | 0.89 | 0.67 | 0.75 | 236.9 |
| vector | 0.74 | 0.95 | 0.67 | 1.0 | 549.9 (v3, embeddings cached) |
| hybrid | 0.63 | 1.0 | 1.0 | 1.0 | 544 (median of 5 runs, range 461–846) |

Decision — VECTOR_INDEX_TYPE = bbq_hnsw (measured after re-ingestion: identical quality on v3, vector hit@1 0.74 / recall@5 0.95, hybrid 0.63 / 1.0) · SEARCH_RRF_K = 60 · why: bbq_hnsw gave the same metrics for far less memory (estimate from bytes per dimension, not measured: ≈0.2 GB vs ≈1.6 GB per 1M × 1,536-dim vectors for int8_hnsw), so we kept it. rrf_k 100 vs 60 gave identical hybrid metrics (hit@1 0.63, recall@5 1.0, MRR 0.80), so we kept the code default. Hybrid gets the best of both on recall: exact identifier 0.67 → 1.0 vs vector, paraphrase 0.75 → 1.0 vs bm25. But its hit@1 (0.63) is below vector alone (0.74): on some questions BM25's confident wrong first answer pushes the right chunk to rank 2–3. Changing k doesn't fix that; reranking partly does (lab 4).

## Lab 4 — Rerank and "not found"
Prompt: "Without reading .env, print the rrf_k value that the search settings actually load." Then --modes hybrid hybrid_rerank, then --calibrate.
Refused / corrected: Rounding the threshold up to -7.0 cost one answerable question with no gain; corrected to -7.5. The -7.5 lived only in .env (never committed), so nothing recorded the decision; added it to the tracked env.example (commit 1e564d0) instead of rewording an existing commit.
Decision — GATE_THRESHOLD = -7.5 (cross-encoder logit, hybrid_rerank) · the error we avoid first: false "not found" (refusing a question the docs can answer) · why: `--calibrate` gave -7.0421 (not_found_rate 0.80, false_not_found_rate 0.05, balanced accuracy 0.87), but that value sits on a question's score. Rounding up to -7.0 refused one more answerable question (false_not_found_rate 0.11, balanced accuracy 0.85) and caught no more unanswerable ones. Rounding down to -7.5 keeps 0.80 / 0.05 / 0.87 with a margin below the boundary. Limits: small sample (24 questions in eval/retrieval_questions.json: 5 unanswerable, 19 answerable, so one question moves not_found_rate by 20 points and false_not_found_rate by ~5); the score depends on RERANK_MODEL, so recalibrate if the reranker changes.
Rerank effect: hit@1 0.63 → 0.68, MRR 0.80 → 0.82, gate balanced accuracy 0.50 → 0.87 · cost: p50 ~130–400 ms → ~720 ms (30 candidates scored on CPU), multi-document recall@5 1.0 → 0.88 (each chunk is scored alone, so the second document of a two-document answer can be pushed out of the top 5).

## Lab 5 — Telemetry
Prompt: ______
Refused / corrected: ______
Decision — fields added beyond the contract: ______ · never sent, and why: ______
Dashboard — indicator 1: ______ tells an on-call team that ______
Dashboard — indicator 2: ______ tells ______
