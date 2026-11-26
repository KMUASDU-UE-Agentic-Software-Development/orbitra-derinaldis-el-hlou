# Session 6 — working notes

Short notes for your final presentation, 2 minutes at the end of each lab. Nothing to hand in.
Numbers come from `python -m orbitra.search.evaluate` or Kibana, never from memory.

Team: ______ · Elasticsearch version (smoke test): ______

For every lab: **your prompt**, **what Claude got wrong or proposed that you refused**, **your
decision and why**.

## Lab 1 — Index
Prompt: ______
Refused / corrected: ______
Decision — versions kept behind the alias (INDEX_KEEP_VERSIONS): ____ · why: ______
Second ingestion: embedding tokens billed = ____ · why: ______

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
