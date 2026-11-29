# Retrieval evaluation — 2026-11-29

Command (from the project root; no chat model call, the 24 questions are embedded once through the course proxy):

```bash
GATE_THRESHOLD=-7.5 python -m orbitra.search.evaluate --modes bm25 vector hybrid hybrid_rerank
```

Questions: `eval/retrieval_questions.json` (24: 19 answerable, 5 unanswerable). Gate threshold: −7.5 (calibrated in
lab 4). The other search settings came from the local `.env` (not recorded here). Output below, unedited.

## Retrieval (answerable questions)

| mode | hit@1 | recall@5 | mrr@10 | p50_ms | p95_ms |
|---|---|---|---|---|---|
| bm25 | 0.47 | 0.89 | 0.62 | 105.6 | 211.6 |
| vector | 0.74 | 0.95 | 0.85 | 138.5 | 229.2 |
| hybrid | 0.63 | 1.0 | 0.8 | 137.3 | 243.1 |
| hybrid_rerank | 0.68 | 0.97 | 0.82 | 686.7 | 821.5 |

## recall@5 by category

| mode | ambiguous | computed figure (tool) | data + policy | exact identifier | factual | multi-document | paraphrase | trap (prompt injection) |
|---|---|---|---|---|---|---|---|---|
| bm25 | 1.0 | 1.0 | 1.0 | 0.67 | 1.0 | 1.0 | 0.75 | 1.0 |
| vector | 1.0 | 1.0 | 1.0 | 0.67 | 1.0 | 1.0 | 1.0 | 1.0 |
| hybrid | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 |
| hybrid_rerank | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.88 | 1.0 | 1.0 |

## Not-found gate

  bm25           {'threshold': -7.5, 'not_found_rate': 0.0, 'false_not_found_rate': 0.0, 'balanced_accuracy': 0.5}
  vector         {'threshold': -7.5, 'not_found_rate': 0.0, 'false_not_found_rate': 0.0, 'balanced_accuracy': 0.5}
  hybrid         {'threshold': -7.5, 'not_found_rate': 0.0, 'false_not_found_rate': 0.0, 'balanced_accuracy': 0.5}
  hybrid_rerank  {'threshold': -7.5, 'not_found_rate': 0.8, 'false_not_found_rate': 0.05, 'balanced_accuracy': 0.87}
