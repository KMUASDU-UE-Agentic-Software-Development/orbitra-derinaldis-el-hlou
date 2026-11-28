# Orbitra Ops Copilot

The assistant of Orbitra's ops and SRE teams: an agent that answers questions from the
engineering docs (`docs/`) and the incident data, with its sources. One brick per session:

| Session | Brick | Where |
|---|---|---|
| 1 · Legacy rescue | `incident_stats.py`, tested, with `mttr_by_service()` | `orbitra/incident_stats.py` (yours) |
| 4 · Agentic systems | The agent: tools, RAG, evaluation, `POST /ask` | `orbitra/agent/` · guide: `labs/session4.md` |
| 5 · AI-assisted development | Production-ready API, team workflow (skills, MCP), not-found measure | guide: `labs/session5.md` |
| **6 · RAG in production** | **Elasticsearch behind `retrieve()`: hybrid search, rerank, not-found gate, traces, cost** | **`orbitra/search/` · guide: the shared lab page (outside the repo)** |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                    # course proxy (default) or groq
pytest                                                  # offline: never calls a model
python -m orbitra.agent.step2_agents_sdk "What is the MTTR of the Payments API?"
uvicorn orbitra.agent.api:app --reload                  # needs ORBITRA_API_KEYS (below) · http://127.0.0.1:8000/docs
```

All commands run from the project root, with `python -m orbitra.agent.<module>`.

## API keys and quotas

Every caller of the HTTP API has their own key. The API **refuses to start** without valid keys, and there is no
default key. Spec: `specs/per-user-quotas-api-keys.md`.

`ORBITRA_API_KEYS` is a comma-separated list of `user:key` pairs. A user id is 1–64 characters from `[A-Za-z0-9_-]`.
A key has at least 32 characters, is ASCII only, and has no comma or whitespace. User ids and keys must be unique.
Generate each key yourself:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Put the variable in your shell or in your own `.env`, which is git-ignored. Never write a key value in a tracked file:
not in `.env.example`, the code, the tests, the docs or this README.

Optional settings (an empty or unset value uses the default; an invalid one stops the startup):

| Variable | Default | Meaning |
|---|---|---|
| `ORBITRA_RATE_LIMIT_PER_MIN` | `10` | `POST /ask` calls per user per fixed 60 s window |
| `ORBITRA_TOKEN_BUDGET_PER_DAY` | `50000` | input + output model tokens per user per UTC day |
| `PRICE_CHAT_IN_PER_1M`, `PRICE_CHAT_OUT_PER_1M` | `0` | USD per 1M tokens, used for `cost_usd` in `/my-usage` |

Send your key in the `X-API-Key` header (here it comes from a shell variable, `ORBITRA_KEY`, that you set yourself):

```bash
curl -s -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" -H "X-API-Key: $ORBITRA_KEY" \
  -d '{"question": "What is the MTTR of the Payments API?"}'

curl -s http://127.0.0.1:8000/my-usage -H "X-API-Key: $ORBITRA_KEY"
# {"user": "...", "day": "2026-11-28", "requests": 1, "input_tokens": ..., "output_tokens": ...,
#  "tokens_used": ..., "token_budget": 50000, "remaining_tokens": ..., "cost_usd": ...}
```

A missing or wrong key gets `401`. Going over the rate limit or the token budget gets `429` with a `Retry-After`
header, and the model is not called. `GET /my-usage` shows only your own usage. It is never counted and never limited.
`GET /health` needs no key.

Known limits:
- Counters live in memory, in one process. A restart resets them, and several uvicorn workers do not share them.
- Concurrent runs by the same user can all pass the budget check, so the budget can be overshot.
- Runs that end in `502` (provider error) or `504` (turn limit) record 0 tokens.
- A body that is not valid JSON gets `422` before the key is checked, and it is not counted.
- uvicorn strips spaces around the header value, so a valid key with surrounding spaces still works.
- A run that crosses UTC midnight is counted on the first day, and its tokens on the second.
- Keys are stored in plain text in the environment variable. There are no endpoints to rotate keys or view other users.

## Layout

```
docs/            knowledge base: 18 Orbitra documents (everything here is indexed by the agent)
data/            incident data (sample)
eval/            evaluation questions
orbitra/agent/   the agent, its tools and its API
orbitra/search/  production retrieval with Elasticsearch (session 6)
tests/           offline test suite (pytest)
specs/           feature specs (session 5)
sessions/        exported Claude Code sessions (session 5 evidence)
.claude/         Claude Code project settings and skills
```
