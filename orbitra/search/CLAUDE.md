# orbitra/search — session 6: production retrieval and telemetry

## Commands
- `python -m orbitra.search.smoke_test` · `python -m orbitra.search.ingest [--dry-run|--rollback]`
- `python -m orbitra.search.evaluate --modes ...` (retrieval only, no model call)
- `--e2e` and the agent CLI call the model and cost tokens: ask first.

## Rules
- Retrieval lives behind `orbitra/agent/rag_index.retrieve(query, k)`: `RETRIEVAL_BACKEND=memory`
  (in-memory baseline) or `elasticsearch` (this package). Never change the agent or `rag_search`
  to switch backends.
- Elasticsearch indices are `orbitra-<team>-*`, read through the alias, never a versioned index.
  Keep the mapping `"dynamic": "strict"`.
- The tests in `tests/test_search_*.py` are the specification: never edit them to make them pass.
- Implement only the TODO you are asked for. Do not propose or write the solution of another
  TODO, and do not choose a value marked YOUR DECISION: ask me.
- Telemetry (`telemetry.py`) is best effort: it never raises into `ask()`, and a trace never
  contains credentials or the content of `.env`.
