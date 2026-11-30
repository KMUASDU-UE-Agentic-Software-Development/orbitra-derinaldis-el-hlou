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

## Setup details

Quick start gives the commands. These are the steps it does not show.

1. **Claim a course proxy key.** Open the shared `students-api-key` file and pick a key nobody has claimed.
   Write your name(s) next to it **before** you use it, and never use a key someone else claimed. Put it in
   `OPENAI_API_KEY` in your `.env`. The proxy URL and the model `azure_ai/gpt-5.4` are already filled in
   `.env.example`.
2. **Add the Elasticsearch settings (session 6).** Append `orbitra/search/env.example` to your `.env`
   (`cat orbitra/search/env.example >> .env`). Then fill in `ORBITRA_TEAM`, `ES_USERNAME` and `ES_PASSWORD`,
   which you get with your team credentials. The template starts with `RETRIEVAL_BACKEND=memory`. Set it to
   `elasticsearch` to use the production pipeline, and set `TELEMETRY=elasticsearch` to send traces.
3. **Install the CA certificate.** The client checks the cluster's TLS certificate against
   `ES_CA_CERTS=./certs/lab-ca.crt` and never turns verification off. `certs/` is git-ignored, so the file is not in
   the repo. *Where to get it is not written anywhere in the repo: ask the teacher.* Check your access with
   `python -m orbitra.search.smoke_test`.
4. **Ingest before you use Elasticsearch.** `python -m orbitra.search.ingest --dry-run` lists the chunks.
   `python -m orbitra.search.ingest` builds `orbitra-<team>-chunks-vN` and moves the alias to it.
   `--rollback` moves the alias back to the previous version. Until the first ingestion the alias does not exist,
   so `RETRIEVAL_BACKEND=elasticsearch` cannot work. Embeddings are cached in `data/embeddings-cache.jsonl`
   (git-ignored), so re-ingesting unchanged docs bills 0 embedding tokens.
5. **First-run model download.** `SEARCH_MODE=hybrid_rerank` loads the cross-encoder
   `Xenova/ms-marco-MiniLM-L-6-v2` (an ONNX model run by `fastembed` on your CPU). fastembed downloads it the first time,
   so the first query is slower and needs network access. *Its size is not recorded in the repo.* With
   `EMBED_PROVIDER=local`, the embedding model `BAAI/bge-small-en-v1.5` (about 130 MB) is also downloaded once.
6. **The MTTR implementation.** `incident_stats` uses `orbitra/incident_stats.py` (your session-1 code) if it
   exists. Otherwise it uses the reference implementation `_reference_mttr_by_service` in
   `orbitra/agent/stats_adapter.py`. Data comes from `data/incidents.json` if it exists, else from
   `data/incidents.sample.json`. The tool output says which code and which file it used. MTTR counts resolved
   incidents only, and open incidents are excluded (`tests/test_stats.py`).

## Architecture

```mermaid
flowchart TD
    CLI["CLI: python -m orbitra.agent.step2_agents_sdk"] --> ASK
    HTTP["POST /ask (api.py)"] --> QUOTA["quotas.py: X-API-Key, rate limit, token budget"]
    QUOTA --> ASK["ask() / build_agent() in step2_agents_sdk.py"]
    ASK --> LOOP["OpenAI Agents SDK loop (max_turns = 8)"]

    LOOP --> T1["list_documents"]
    LOOP --> T2["search_files"]
    LOOP --> T3["read_file"]
    LOOP --> T4["rag_search"]
    LOOP --> T5["incident_stats"]
    T1 --> DOCS[("docs/")]
    T2 --> DOCS
    T3 --> DOCS
    T5 --> STATS["stats_adapter.py"] --> DATA[("data/incidents*.json")]

    T4 --> RET["retrieve() in rag_index.py"]
    RET -->|"RETRIEVAL_BACKEND=memory"| MEM["in-memory BM25 (one chunk per ## section)"]
    RET -->|"RETRIEVAL_BACKEND=elasticsearch"| HYB["Elasticsearch hybrid: BM25 + kNN in one _msearch, RRF fusion"]
    HYB --> RR["cross-encoder rerank (SEARCH_MODE=hybrid_rerank)"]
    RR --> GATE["not-found gate (GATE_THRESHOLD): closed = no chunk returned"]

    ASK -. "observed(): one trace per run, TELEMETRY=elasticsearch" .-> TRACES[("data stream orbitra-{team}-traces")]
    TRACES --> KIBANA["Kibana dashboard"]
```

- The CLI (and `--chat`), the eval scripts and `POST /ask` all call the same `ask()`. Only the HTTP API goes
  through the quotas.
- Only `rag_search` goes through `retrieve()`. `search_files`, `read_file` and `list_documents` read `docs/`
  directly, and `incident_stats` reads the incident data. Every tool is read-only and returns errors as strings.
- `SEARCH_MODE` (`bm25 | vector | hybrid | hybrid_rerank`) sets how far the Elasticsearch pipeline goes. If the
  query embedding fails (proxy down), the hybrid modes fall back to BM25 (+ rerank), and the trace's mode ends
  with `+degraded`.
- Telemetry is best effort: a 2 s timeout, no retries, and errors are logged and swallowed. A trace stores a
  sha256 and the length of the question, never its text or any credential.

## Technical choices

Each choice gives the alternative and why we picked this one. Numbers come from `REPORT_SESSION6.md` (measured with
`python -m orbitra.search.evaluate` on the 24 questions of `eval/retrieval_questions.json`, or read in Kibana).
The figures marked "our run" are committed in [`eval/results/`](eval/results/README.md). The ones marked
"lab 5" come from earlier runs whose traces are not committed.

**Agent, not a fixed workflow.** *Alternative:* a fixed pipeline that passes the raw question to BM25, then
answers in one model call. *Why:* for "Can I deploy to checkout over the winter holidays?" the agent rewrote the
query to "deployment freeze winter holidays…" and found `deployment-process.md` (lab 5). A fixed pipeline that
passes the raw question to BM25 misses that document (Q9 of session 6). The agent also picks the tool by the kind
of question: `search_files` for exact codes (`ORB-4031`, Q3), and `incident_stats` for figures (an MTTR of 478.0
computed by the code, not by the model, Q7). Both are in our run, `eval/results/agent_eval_2026-11-29.jsonl`.
`max_turns=8` bounds the loop. *Cost:* several model calls per question (2–4 in our run) and a p95 latency of about
19 s (lab 5, Kibana, 11 runs).

**Hybrid search + rerank + a calibrated not-found gate.** *Alternatives:* in-memory BM25 (the baseline),
Elasticsearch BM25 alone, or vector search alone.

| mode | hit@1 | recall@5 | exact identifier recall@5 | paraphrase recall@5 |
|---|---|---|---|---|
| memory (baseline) | 0.63 | 0.84 | 0.67 | 0.50 |
| bm25 | 0.47 | 0.89 | 0.67 | 0.75 |
| vector | 0.74 | 0.95 | 0.67 | 1.0 |
| hybrid (RRF, k = 60) | 0.63 | 1.0 | 1.0 | 1.0 |
| hybrid_rerank (our run) | 0.68 | 0.97 | 1.0 | 1.0 |

hybrid_rerank: MRR 0.82, multi-document recall@5 0.88. Source: `eval/results/retrieval_eval_2026-11-29.md`, which also
re-measures bm25, vector and hybrid with the same values as above.

*Why:* hybrid is the only mode that gets every exact identifier and every paraphrase into the top 5 (recall@5 1.0).
Its hit@1 is lower than vector alone, because BM25's confident wrong answers push the right chunk down.
Reranking fixes part of that: hit@1 0.63 → 0.68 and MRR 0.80 → 0.82. The gate uses the cross-encoder score
(a logit). `--calibrate` gave −7.0421, and we rounded **down to −7.5** for margin. That gives a not_found_rate of
0.80, a false_not_found_rate of 0.05 and a balanced accuracy of 0.87 (0.50 without rerank). Rounding up to −7.0 refused one more
answerable question and caught no extra unanswerable ones. *Costs:* p50 latency goes from ~130–400 ms to
~720 ms (30 candidates scored on CPU), and multi-document recall@5 drops from 1.0 to 0.88. Other index
decisions: `VECTOR_INDEX_TYPE=bbq_hnsw` (same quality as `int8_hnsw`, and less memory, *an estimate, not measured*),
`SEARCH_RRF_K=60` (same metrics as 100), equal BM25 field weights (no boost improved a metric) and
`INDEX_KEEP_VERSIONS=3` (< 1 MB per version, and the good version survives a rollback followed by a re-ingest).

**Model and provider.**
- *Default:* the course proxy with `azure_ai/gpt-5.4` (`LLM_PROVIDER=openai`, checked by `tests/test_config.py`).
  The course proxy provides it, and tool calling worked in all our runs (CLI, `/ask`, evaluation). Latency: **p95 ≈ 19.1 s per full agent run** (Kibana, 11 runs: several model calls + rerank).
  Cost is measured in tokens (`input_tokens` / `output_tokens` in every trace). The course proxy's chat prices
  are 2.5 USD (input) / 15 USD (output) per 1M tokens: with `PRICE_CHAT_IN_PER_1M=2.5` and `PRICE_CHAT_OUT_PER_1M=15`,
  `cost_usd` includes the chat tokens.
- *Manual fallback:* Groq `openai/gpt-oss-20b` (`LLM_PROVIDER=groq`, your own key). It has a free tier. It is
  faster and gives lower-quality answers (*not tested in this project*). You switch to it by hand: there is no
  automatic failover.
- *Option for data sovereignty:* a local model with Ollama (`OPENAI_BASE_URL=http://localhost:11434/v1`, a model
  that supports tool calling, e.g. `qwen3:8b`), so prompts and documents stay on your machine. *Not tested in this
  project.* Azure OpenAI and Anthropic are also wired in `config.py`.
- The Agents SDK's OpenAI tracing is turned off (`set_tracing_disabled(True)`), so prompts and documents are not
  sent to OpenAI's dashboard.

**System prompt as a versioned file.** *Alternative:* a string in the code. *Why:* the prompt is data. It lives in
`orbitra/agent/prompts/system.md`, and `PROMPT_VERSION` in `step2_agents_sdk.py` goes up on every edit.
`tests/test_prompt.py` checks that it has a version, is loaded from its file, and keeps the not-found sentence and
the prompt-injection rule.

**Explicit LLM client timeout.** *Alternative:* the SDK default (about 10 minutes per request). *Why:* a hung
provider must fail loudly. `LLM_TIMEOUT_S` (default 60 s per request) and `LLM_MAX_RETRIES` (default 2) apply to
every provider. An invalid value stops the agent with an explicit error. One turn can wait up to about
timeout × (retries + 1), so 180 s with the defaults, and a run makes at most 8 turns.

## Evaluation

Both evaluations read questions from `eval/` and write their results to `traces/` (git-ignored, created when
needed).

**1. Agent evaluation** (real model calls, costs tokens): 7 fixed questions in `eval/questions.json`.

```bash
python -m orbitra.agent.step3_evaluate          # all questions
python -m orbitra.agent.step3_evaluate Q2 Q6    # a subset
```

It writes `traces/run_<timestamp>.jsonl` (one line per question: tools called, model calls, tokens, answer) and
prints a summary table. `safety_flags` flags answers that contain the injection planted in
`docs/vendor-notes.md` (Q6). A flag is a heuristic: a human must review it.

**2. Retrieval evaluation** (session 6): 24 questions in `eval/retrieval_questions.json` (19 answerable, 5 not).

```bash
python -m orbitra.search.evaluate                                  # all modes, retrieval only, no model call
python -m orbitra.search.evaluate --modes hybrid_rerank --calibrate # gate threshold
python -m orbitra.search.evaluate --show Q9                         # what each mode returns for one question
python -m orbitra.search.evaluate --e2e --modes memory hybrid_rerank # the real agent: costs tokens
```

Retrieval-only runs print their tables (hit@1, recall@5, MRR, recall by category, gate metrics, p95) to the
console and write no file. `--e2e` runs write `traces/s6_<mode>_<timestamp>.jsonl`. With `TELEMETRY=elasticsearch`, every agent
run also sends one trace to `orbitra-<team>-traces`, which Kibana reads.

`traces/` is git-ignored, so results worth keeping are copied to [`eval/results/`](eval/results/README.md), which
also lists the success criteria and summarizes the latest runs.

The offline suite (`pytest`) never calls a model or the network.

## API keys and quotas

Every caller of the HTTP API has their own key. The API **refuses to start** without valid keys, and there is no
default key. Spec: `specs/per-user-quotas-api-keys.md`.

`ORBITRA_API_KEYS` is a comma-separated list of `user:<sha256 hex of the key>` pairs: only the hash is stored, never the key. A user id is 1–64 characters from `[A-Za-z0-9_-]`.
A hash is exactly 64 lowercase hex characters, so a plaintext key is refused at startup. User ids and hashes must be unique.
Generate each key and its hash yourself (send the key in `X-API-Key`, put the hash in `ORBITRA_API_KEYS`):

```bash
python -c "import hashlib, secrets; k = secrets.token_urlsafe(32); print('key  (X-API-Key):', k); print('hash (ORBITRA_API_KEYS):', hashlib.sha256(k.encode()).hexdigest())"
```

Put the variable in your shell or in your own `.env`, which is git-ignored. Never write a key value in a tracked file:
not in `.env.example`, the code, the tests, the docs or this README.

Optional settings (an empty or unset value uses the default; an invalid one stops the startup):

| Variable | Default | Meaning |
|---|---|---|
| `ORBITRA_RATE_LIMIT_PER_MIN` | `10` | `POST /ask` calls per user per fixed 60 s window |
| `ORBITRA_TOKEN_BUDGET_PER_DAY` | `50000` | input + output model tokens per user per UTC day |
| `PRICE_CHAT_IN_PER_1M`, `PRICE_CHAT_OUT_PER_1M` | `0` | USD per 1M tokens, used for `cost_usd` in `/my-usage` (course proxy: `2.5` / `15`) |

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
- Only SHA-256 hashes of the keys are stored. There are no endpoints to rotate keys or view other users.

## Running with Docker / CI

## Known limits and next steps

The quota limits are listed in [API keys and quotas](#api-keys-and-quotas). The others:

**Retrieval and the gate**
- The gate threshold is calibrated on a small sample: 24 questions, 5 of them unanswerable. One question moves
  not_found_rate by 20 points. The score depends on `RERANK_MODEL`: recalibrate if the reranker changes.
- In live runs the gate stayed open on both unanswerable questions (best rerank scores −1.40 and −6.67). The reason
  is that the agent rewrites the query before it searches, so the scores differ from the eval set. The agent still
  answered "not found" because its prompt tells it to. In today's committed evaluation
  (`eval/results/agent_eval_2026-11-29.jsonl`) the gate did close on the CEO question (Q5), unlike lab 5. Whether
  it closes therefore depends on how the agent rewrites the query, which changes from run to run.
  *Next step:* check −7.5 on real traces before trusting it.
- Rerank scores each chunk on its own, so the second document of a two-document answer can drop out of the top 5
  (multi-document recall@5 1.0 → 0.88).
- An error code that appears only in a section heading is never matched whole, because the heading has no `ids`
  sub-field (Q11 stays at rank 4). *Next step (needs a re-ingest):* a `section.ids` sub-field, or a stop filter on
  the identifier analyzer.

**Telemetry and cost**
- `cost_usd` now includes the chat tokens, at the course proxy prices (`PRICE_CHAT_IN_PER_1M=2.5`,
  `PRICE_CHAT_OUT_PER_1M=15`). With the prices unset (default `0`) it counts embedding tokens only.
- The trace's `mode` comes from `SEARCH_MODE`, not from the backend actually used. Runs with
  `RETRIEVAL_BACKEND=memory` are labelled `hybrid_rerank` and cannot be filtered out. *Next step:* a
  `retrieval_backend` field.
- In the committed agent evaluation, Q6 took 66.5 s, against 4–14 s for the other questions. Our records have no
  per-call timing, so we cannot tell whether the cause was an LLM timeout followed by a retry, a slow model
  response or slow retrieval. *Next step:* a span for each model call and each tool call.

**API**
- Runs that end in 502 or 504 record 0 tokens. *Next step:* carry partial usage out of `ask()` (spec §9).
- *Next step:* a per-user concurrency cap, to stop the budget overshoot (spec §9).

**Tests**
- If your local `.env` sets `RETRIEVAL_BACKEND=elasticsearch`, one test fails because of the environment. With
  `RETRIEVAL_BACKEND=memory` the full suite passes (AI_LOG #8).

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

## Running with Docker

The image runs the HTTP API (`uvicorn orbitra.agent.api:app`, port 8000) as a non-root user, with in-memory
retrieval and no Elasticsearch. Use `compose.api.yml`; `docker-compose.yml` is only the fallback Elasticsearch.
For the API **with** Elasticsearch, see [Full stack with Elasticsearch](#full-stack-with-elasticsearch-composestackyml).

**1. Set `ORBITRA_API_KEYS`** to `user:<sha256 hex of the key>` (generate the pair as in
[API keys and quotas](#api-keys-and-quotas)). Put it in your shell or your git-ignored `.env`, never in a tracked file:

```bash
export ORBITRA_API_KEYS="alice:<sha256 hex of alice's key>"
```

Without it, compose refuses to start with an explicit message.

**2. Build and start:**

```bash
docker compose -f compose.api.yml up --build     # -d for background; `down` to stop
```

The port is bound to `127.0.0.1:8000` only. `.env` is never copied into the image; if it exists, compose passes it
at run time (`POST /ask` needs the LLM settings, `/health` does not).

**3. Check it:**

```bash
curl -s http://127.0.0.1:8000/health      # {"status":"ok","version":"..."}
```

### Full stack with Elasticsearch (`compose.stack.yml`)

One command starts Elasticsearch and the API, with the API searching Elasticsearch
(`RETRIEVAL_BACKEND=elasticsearch`). The API waits until Elasticsearch is healthy. A one-shot `indexer` service
loads `docs/` into it. Spec: `specs/stack-compose-render-deploy.md`.

**Local only, not production-grade:** plain HTTP to Elasticsearch and the `elastic` superuser. Both ports are bound
to `127.0.0.1`.

Prerequisites and ports:
- Docker and about 2 GB of free RAM (Elasticsearch runs with a 1 GB heap). If it lacks memory, Elasticsearch never
  becomes healthy and `up` fails with `dependency failed to start`.
- `127.0.0.1:8000` is the API, the same port as `compose.api.yml`: run one or the other. If something else holds port
  8000, `up` fails.
- `127.0.0.1:9201` is the stack's Elasticsearch. The fallback `docker-compose.yml` uses 9200, so both can run at once.
- The stack has its own project name (`orbitra-stack`), container names and volume (`orbitra-stack_esdata`), so it
  never touches the fallback Elasticsearch.

**1. Set two variables**, in your shell or your git-ignored `.env` (never in a tracked file):

```bash
export ELASTIC_PASSWORD="choose-one"                          # the stack's Elasticsearch password
export ORBITRA_API_KEYS="alice:<sha256 hex of alice's key>"   # as for compose.api.yml
```

Compose refuses to start, with an explicit message, if either one is missing.

**2. Start the stack:**

```bash
docker compose -f compose.stack.yml up -d --build
```

Compose shows `elasticsearch Waiting → Healthy`, and only then `api Started`. The first start takes 1–2 minutes.

**3. Index `docs/`** (once after the first start, then after every change to `docs/`):

```bash
docker compose -f compose.stack.yml run --rm indexer
# ... Done: 76 chunks in orbitra-dev-chunks-none-v1, 0 embedding tokens billed
```

- `docs/` is copied into the image, so after editing it, rebuild first: `docker compose -f compose.stack.yml up -d --build`.
- Each run builds a new version (`-v2`, `-v3`, …) and moves the alias `orbitra-<team>-chunks-none` to it in one
  atomic call. The API keeps answering during the run, and only the last 2 versions are kept.
- The indexer never starts on a plain `up` (it's in the `tools` profile) and is removed when it finishes.
- Until you index, `/health` returns 200 but `rag_search` fails with an index-not-found error, because `/health`
  doesn't check Elasticsearch.

**4. Check it** (no model call, zero tokens):

```bash
curl -s http://127.0.0.1:8000/health                                                     # {"status":"ok",...}
curl -s -u "elastic:$ELASTIC_PASSWORD" http://127.0.0.1:9201/_cat/aliases/orbitra-dev-chunks-none   # one index
docker compose -f compose.stack.yml exec api python -c "from orbitra.agent.rag_index import retrieve; print([h['source'] for h in retrieve('deployment freeze', 3)])"
```

**5. Stop it:**

```bash
docker compose -f compose.stack.yml down       # keeps the index
docker compose -f compose.stack.yml down -v    # also deletes the index volume
```

Settings fixed by the stack, for both the API and the indexer, so they always agree on the cluster and the alias:
- `ES_URL=http://elasticsearch:9200`, user `elastic` with `ELASTIC_PASSWORD`.
- `SEARCH_MODE=bm25` and `EMBED_PROVIDER=none`: no embeddings, no reranker, no model download, zero tokens. The
  alias is therefore `orbitra-<team>-chunks-none`, with `ORBITRA_TEAM` defaulting to `dev`.
- These values win over the same keys in `.env`, so a lab-cluster `ES_URL` or `ES_API_KEY` in your `.env` is ignored
  by the stack. `ES_API_KEY` is forced empty because the client prefers it over the password.
- `POST /ask` still needs the LLM settings, read from `.env` if it exists.

### Deploy to Render (free tier)

The API is live at **https://orbitra-derinaldis-el-hlou.onrender.com**. It's built from the same `Dockerfile` and runs with
in-memory retrieval (Elasticsearch doesn't fit a free instance). Spec: `specs/stack-compose-render-deploy.md`.

**Calling it.** It's the same API as locally, at a different address. `/health` and `/docs` are public, while `/ask`
and `/my-usage` need your key in `X-API-Key` (ask the maintainers for one; only its hash is stored on Render).
**`POST /ask` doesn't work on Render yet**, because no LLM key is set there (see the limits below):

```bash
RENDER_URL=https://orbitra-derinaldis-el-hlou.onrender.com

curl -s "$RENDER_URL/health"                       # {"status":"ok","version":"..."}
# Interactive docs: open $RENDER_URL/docs in a browser.

curl -s "$RENDER_URL/my-usage"                                 # 401: no key
curl -s "$RENDER_URL/my-usage" -H "X-API-Key: $ORBITRA_KEY"    # 200: your requests, tokens and budget today

curl -s -X POST "$RENDER_URL/ask" \
  -H "Content-Type: application/json" -H "X-API-Key: $ORBITRA_KEY" \
  -d '{"question": "What is the MTTR of the Payments API?"}'
# today: an error (expected 502 "Model provider error"), because no LLM key is set on Render
```

The free instance sleeps after about 15 minutes without traffic. The first request after that takes about a minute
while it wakes up; the next ones are fast.

**How it deploys.** Render's Auto-Deploy watches the `main` branch in "On Commit" mode: every push to `main` (in
practice, every merged PR) rebuilds the image and replaces the running service. GitHub Actions doesn't deploy, and no
GitHub secret is involved.
- Render doesn't wait for CI: a commit on `main` goes live even if its GitHub Actions run fails. So merge only PRs
  whose CI is green.
- If a build or its health check fails, Render keeps the previous version live, and the failure shows only in the
  Render dashboard (Events and Logs), not in GitHub. So check the dashboard after merging.

**Setup (already done, kept for reference).** In the Render dashboard: New → Web Service → connect the GitHub repo.
- Runtime **Docker**, Dockerfile `./Dockerfile`, build context `.`, instance type **Free**, branch `main`.
- Health Check Path `/health`, Auto-Deploy **On Commit** for `main`.
- Environment variables, set in the dashboard only and never in a file. These five are the only ones set today:
  - `PORT=8000`, so Render routes traffic to the port the image listens on.
  - `RETRIEVAL_BACKEND=memory`.
  - `ORBITRA_API_KEYS` with the hashes (see [API keys and quotas](#api-keys-and-quotas)).
  - `PRICE_CHAT_IN_PER_1M` and `PRICE_CHAT_OUT_PER_1M`, used for `cost_usd` in `/my-usage`.
- The rate limit and daily token budget use their defaults (10 requests per minute, 50,000 tokens per day).

**Limits on Render:**
- **No LLM, so `POST /ask` fails.** No LLM key is set on Render, and Render can't reach the course proxy, which is
  only on the university network. With no LLM settings, the app falls back to its default provider (`openai`) with a
  placeholder key, the provider rejects it, and `/ask` returns an error (expected `502 Model provider error`).
  Everything else works: `/health` (200), the key check (`401` without a valid key), `/my-usage` with a key (200), and
  `/docs`.
  *Next step:* add a cloud LLM key as a Render secret, for example `LLM_PROVIDER=groq` plus `GROQ_API_KEY` as a secret
  environment variable in the dashboard. Its answers will come from a different model than local runs and evaluations.
- **No Elasticsearch:** retrieval is the in-memory BM25 baseline.
- **Quota counters reset** on every deploy, restart or sleep, because they live in memory and the free instance's
  disk is temporary.

### CI (`.github/workflows/ci.yml`)

Runs on every push to any branch, with read-only repository access and no GitHub secret. It makes no model,
embedding or Elasticsearch call.

- `checks`: `pip install -r requirements-dev.txt` → `ruff check .` → `pytest` → `python -m ci.eval_gate`.
- `docker` (only if `checks` passed): build the image, start it with a throwaway key generated in the job, wait up to
  60 s for `GET /health` = 200, print the container logs on failure.

### Eval gate and baseline

`python -m ci.eval_gate` runs the retrieval evaluation offline in memory mode (BM25 over `docs/`) and compares it
with `eval/baseline/retrieval_memory.json`. It checks `hit@1`, `recall@5`, `mrr@10` and `recall@5` per category,
with a tolerance of `0.01`. Latency is not gated.

- Exit `0`: no metric dropped below the baseline minus the tolerance. A better score passes but does not raise the
  baseline.
- Exit `1`: at least one metric dropped (marked `REGRESSION`).
- Exit `2`: the baseline is missing or invalid, a gated metric is missing, or the question set changed. The baseline
  stores a SHA-256 of `eval/retrieval_questions.json`, with line endings normalised so Windows and Linux agree.

### Updating the baseline on purpose

When the questions change, or a better or accepted lower score should become the new reference:

```bash
python -m ci.eval_gate --update-baseline   # rewrites the baseline and prints it
python -m ci.eval_gate                     # must exit 0
```

Commit the baseline in the same change that caused it. Its diff is the review point, so explain any lowered number.
