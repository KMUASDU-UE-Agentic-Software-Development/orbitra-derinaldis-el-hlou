# Spec: Full-stack Compose (Elasticsearch + API) and Render deployment (Feature 9 addendum)

> Written with `/spec` on 2026-11-30, as an addendum to `specs/containers-ci-cd.md` (required by the teacher).
> Revised on 2026-11-30: no deploy job in CI. Render auto-deploys from `main` by itself, mode "On Commit" (see §2 and §6).
> You own every line: if you cannot defend a line, delete it.

## 1. Goal
(1) One command starts the whole local stack: Elasticsearch, plus the API using the Elasticsearch retrieval
backend. The API waits for Elasticsearch to be healthy, and one documented one-shot command indexes `docs/`.
(2) The API (memory retrieval mode) runs on a Render free web service built from the existing `Dockerfile`, and
Render redeploys it automatically on every push to `main`.

## 2. In scope
- **New `compose.stack.yml`** with the top-level `name: orbitra-stack` and three services:
  `elasticsearch`, `api` (`RETRIEVAL_BACKEND=elasticsearch`, `depends_on: elasticsearch: condition: service_healthy`),
  and `indexer` (profile `tools`, one-shot `python -m orbitra.search.ingest`).
- Retrieval settings for the stack: `SEARCH_MODE=bm25`, `EMBED_PROVIDER=none` (zero tokens, no model download).
- **Render deployment through Render's own Auto-Deploy** from the `main` branch of the GitHub repo. Render watches
  the repo; no CI job, deploy hook or GitHub secret is involved.
- **New step in the existing `docker` CI job**: `docker compose -f compose.stack.yml --profile tools config -q` with
  dummy values, so a broken stack file turns CI red at zero cost (no container started).
- On Render, **no LLM key is set**, so `POST /ask` returns an error while `/health`, auth (`401`) and `/my-usage`
  work. Documented as a known limitation. Next step: add a cloud LLM key as a Render secret (the course proxy is
  unreachable from Render).
- README: a "Full stack with Elasticsearch" section (up, index, check, down) and a "Deploy to Render" section
  (the public URL, how to call it, the dashboard setup, auto-deploy, free-tier limits).
- `AI_LOG.md` entries for this addendum (project convention).

## 3. Out of scope (explicitly)
- **Any change to `orbitra/` or to existing files under `tests/`.** This includes making `/health` return a commit
  SHA or check Elasticsearch, and catching ES errors in `rag_search`.
- Any change to `Dockerfile`, `.dockerignore`, `docker-compose.yml` (stays the fallback ES), `compose.api.yml`
  (stays the API alone in memory mode), `requirements*.txt`, `pyproject.toml`.
- **A `deploy` job in `.github/workflows/ci.yml`**, a Render deploy hook, the `RENDER_DEPLOY_HOOK_URL` secret, a
  `RENDER_URL` variable, a GitHub Environment, or polling the public `/health` from CI. (Dropped on 2026-11-30:
  Render auto-deploys.)
- Elasticsearch on Render or any other hosted ES. The deployed API runs in memory mode only.
- A least-privilege ES user or role, TLS, or ES API keys for the local stack (it uses the `elastic` superuser, local only).
- Vector, hybrid or rerank modes in the stack, embedding caches, `GATE_THRESHOLD` calibration.
- Auto-indexing on `up` (an init service the API depends on).
- `render.yaml` (Render Blueprint), the Render API, a registry push (GHCR or Docker Hub), staging environments,
  rollbacks, or deploying from branches other than `main`.
- Model calls in CI, and new GitHub Actions beyond `actions/checkout@v4` / `actions/setup-python@v5`.
- New dependencies.

## 4. Interfaces

### 4.1 Variables the code actually reads (from `orbitra/search/settings.py`, `rag_index.py`, `quotas.py`, `config.py`)

| Variable | Read by | Stack value (`compose.stack.yml`) | Render value |
|----------|---------|-----------------------------------|--------------|
| `RETRIEVAL_BACKEND` | `rag_index.retrieve` (default `memory`; the Dockerfile sets `memory`) | `elasticsearch` | `memory` (explicit in the dashboard) |
| `ES_URL` | `settings.py` (default `https://localhost:9200`) | `http://elasticsearch:9200` | unset |
| `ES_USERNAME` / `ES_PASSWORD` | `es_client.make_es` (basic auth) | `elastic` / `${ELASTIC_PASSWORD}` | unset |
| `ES_API_KEY` | `es_client.make_es` (**takes priority over basic auth**) | `""` (forced empty so a lab key in `.env` can't override) | unset |
| `ES_CA_CERTS` | `es_client.make_es` | `""` (plain HTTP, local only) | unset |
| `ORBITRA_TEAM` | `settings.alias` → `orbitra-<team>-chunks-none` | `${ORBITRA_TEAM:-dev}` (same for api and indexer) | unset |
| `SEARCH_MODE` | `settings.py` (default `hybrid_rerank`) | `bm25` | unset |
| `EMBED_PROVIDER` | `settings.py`, `embeddings.make_embedder` (`none` → no embedder, no cache write) | `none` | unset |
| `TELEMETRY` | `settings.py` (default `none`) | `none` | unset |
| `ORBITRA_API_KEYS` | `quotas.QuotaSettings.from_env` (required at startup) | `${ORBITRA_API_KEYS:?…}` (api only) | dashboard (`user:<sha256 hex>`) |
| `ORBITRA_RATE_LIMIT_PER_MIN`, `ORBITRA_TOKEN_BUDGET_PER_DAY` | `quotas.py` | optional, from `.env` | unset (defaults 10 / 50000) |
| `PRICE_CHAT_IN_PER_1M`, `PRICE_CHAT_OUT_PER_1M` | `quotas.py` (`cost_usd` in `/my-usage`) | optional, from `.env` | set in the dashboard |
| `LLM_PROVIDER`, `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `LLM_TIMEOUT_S`, `LLM_MAX_RETRIES` (or the Groq/Azure/Anthropic equivalents) | `config.py`, only on `POST /ask` | from `.env` via `env_file` (`required: false`) | **none set** (known limitation). The app then uses its default provider `openai` with a placeholder key (`config.py:117`), so `/ask` fails. Next step: a cloud LLM key as a Render secret |
| `ELASTIC_PASSWORD` | ES container only | `${ELASTIC_PASSWORD:?set ELASTIC_PASSWORD}` | n/a |
| `PORT` | Render's router (not the app) | n/a | `8000` (matches the image's `CMD … --port 8000`) |

Values set under `environment:` in `compose.stack.yml` override the same keys coming from `env_file: .env`, so a
lab-cluster `ES_URL` or `ES_API_KEY` in `.env` can't leak into the stack. `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS`
and `ORBITRA_TEAM` are interpolated from the shell or from `.env` (Compose reads it for interpolation; it's gitignored).

### 4.2 Commands and files

| Interface | Input | Output | Errors |
|-----------|-------|--------|--------|
| `docker compose -f compose.stack.yml up -d --build` | env `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS` (shell or `.env`) | ES starts. Its healthcheck `curl -fsS -u elastic:$$ELASTIC_PASSWORD "http://localhost:9200/_cluster/health?wait_for_status=yellow&timeout=5s"` (interval 10s, timeout 10s, retries 30, start_period 60s) turns healthy. Only then does `api` start; its existing Dockerfile `HEALTHCHECK` turns healthy and `GET http://127.0.0.1:8000/health` returns 200 | Compose refuses to start, with the `:?` message, if `ELASTIC_PASSWORD` or `ORBITRA_API_KEYS` is unset. If ES never becomes healthy, `api` stays in `Created` and `up` reports `dependency failed to start`. If port 8000 is taken, `up` fails. API exits non-zero on an invalid `ORBITRA_API_KEYS` (existing behaviour) |
| `docker compose -f compose.stack.yml run --rm indexer` | same ES env as `api` (shared through a YAML anchor `x-es-env`); no `ORBITRA_API_KEYS` | Waits for ES healthy, runs `python -m orbitra.search.ingest` against `/app/docs` baked into the image, prints `N chunks from M documents…` then `Done: N chunks in orbitra-<team>-chunks-none-vK, 0 embedding tokens billed`, and exits 0. The alias `orbitra-<team>-chunks-none` points to the new version; versions beyond `INDEX_KEEP_VERSIONS` (2) are deleted | Exit non-zero with the ES client error if ES is unreachable or credentials are wrong. Never starts on a plain `up` (profile `tools`) |
| `indexer` service definition | — | `build: .` + `image: orbitra-api` (same image as `api`, so `run` works even before `up`), `profiles: [tools]`, `restart: "no"`, `healthcheck: disable: true` (the image HEALTHCHECK probes :8000, which the indexer never opens), no ports | — |
| `elasticsearch` service definition | — | Same image/env as `docker-compose.yml` (`${ES_VERSION:-9.5.3}`, single-node, basic licence, security on, HTTP SSL off, `-Xms1g -Xmx1g`). Port `127.0.0.1:9201:9200`. Named volume `esdata` (namespaced as `orbitra-stack_esdata` by the project name) | — |
| `api` service definition | — | `build: .`, `image: orbitra-api`, `env_file: [{path: .env, required: false}]`, `environment:` = `x-es-env` + `RETRIEVAL_BACKEND=elasticsearch` + `ORBITRA_API_KEYS`, port `127.0.0.1:8000:8000`, `depends_on: {elasticsearch: {condition: service_healthy}}` | — |
| `docker compose -f compose.stack.yml down` (`-v` to also drop the index volume) | — | Stops the stack; the fallback ES and `compose.api.yml` are untouched (different project name) | — |
| New step in the `docker` CI job, before `Build image` | env `ELASTIC_PASSWORD: ci-dummy`, `ORBITRA_API_KEYS: ci:<64 × "0">` (dummy, not secrets) | `docker compose -f compose.stack.yml --profile tools config -q` exits 0. `--profile tools` makes the `indexer` service part of the validated model, not just `elasticsearch` and `api` | Invalid YAML, an unknown key, a broken anchor or a missing required variable → non-zero exit, job red |
| Workflow header comment | — | Still "zero model calls, zero tokens, no GitHub Secret"; mentions the stack-file check. Deployment is done by Render, outside the workflow | — |
| Render web service (set up in the dashboard; live) | GitHub repo, branch `main` | Runtime **Docker**, Dockerfile `./Dockerfile`, context `.`, instance **Free**, Health Check Path `/health`, **Auto-Deploy "On Commit", branch `main`**. Env vars in the dashboard, and only these: `PORT=8000`, `RETRIEVAL_BACKEND=memory`, `ORBITRA_API_KEYS`, `PRICE_CHAT_IN_PER_1M`, `PRICE_CHAT_OUT_PER_1M`. Public URL: `https://orbitra-derinaldis-el-hlou.onrender.com` | A failed build or a failed health check keeps the previous version live; the failure is visible in the Render dashboard (Events / Logs), not in GitHub. Missing `ORBITRA_API_KEYS` → the new container exits and the deploy fails |
| Public API on Render | — | `GET /health` (public) → `200 {"status":"ok","version":…}`. `GET /docs` (OpenAPI UI). `POST /ask` with `X-API-Key` and `{"question": "…"}`, and `GET /my-usage` with `X-API-Key`, exactly as locally | `401` missing/wrong key, `422` invalid body, `429` quota. **`POST /ask` with a valid key currently fails** (no LLM key on Render): expected `502 {"detail":"Model provider error: …"}` from `api.py` (the provider rejects the placeholder key) |

## 5. Constraints
- Everything goes through the agent: both the stack and Render run the existing `orbitra.agent.api:app`
  image unchanged. Indexing reuses `orbitra.search.ingest` as is.
- Dependencies: none added. The ES healthcheck uses the `curl` shipped in the official ES image.
- Security:
  - No secret in any file: `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS` and the LLM keys come from the shell or the
    gitignored `.env` (local), or the Render dashboard (prod). `.env` is never committed and never copied into the
    image (`.dockerignore` unchanged).
  - **No GitHub secret is needed for deployment**: Render pulls from GitHub through its own GitHub App connection.
    The workflow keeps `permissions: contents: read` and still uses no secret at all.
  - The real API keys for Render exist only in the dashboard (hashes in `ORBITRA_API_KEYS`) and with their users.
    The README shows calls with `$ORBITRA_KEY`, never a key value.
  - Local stack shortcuts, documented as not production-grade: plain HTTP to ES and the `elastic` superuser.
    Both ports (8000, 9201) are bound to `127.0.0.1` only.
- Cost: zero model calls and zero embedding tokens in the stack (`bm25` + `none`) and in CI. Render free tier
  costs $0. The `config -q` CI step starts nothing. `/ask` on Render spends no tokens today (no LLM key). Once a key
  is added, the existing per-user quotas cap its spend.

## 6. Edge cases
- **ES not indexed yet:** `api` is healthy (`/health` doesn't check ES), but `rag_search` raises an
  `index_not_found` error that the Agents SDK reports to the model as a tool error. The README states the order:
  `up`, then `run --rm indexer`. This is not fixed in code (orbitra/ is frozen).
- **Re-running the indexer:** each run creates a new version and moves the alias atomically. The API keeps
  answering during the run; the oldest versions beyond 2 are deleted.
- **`docs/` changed on the host:** the image has its own copy, so you need `up -d --build` before `run --rm indexer`.
- **`.env` holds lab-cluster ES settings** (`ES_URL`, `ES_API_KEY`, `ES_CA_CERTS`): overridden by `environment:`
  in the stack. `ES_API_KEY` is forced to `""` because `make_es` prefers it over basic auth.
- **`ORBITRA_TEAM` differs between api and indexer:** impossible by construction (one shared anchor).
- **Port clashes:** `compose.api.yml`, the stack, and any container started by hand on `127.0.0.1:8000` exclude each
  other (seen during implementation with a manual `docker run --name orb`). The fallback ES (9200) and the stack ES
  (9201) can coexist.
- **Not enough RAM for ES (≈2 GB):** ES is killed or never becomes healthy, and `up` fails with a dependency error;
  the README states the requirement.
- **Auto-deploy is not gated by CI:** Auto-Deploy is set to "On Commit", so Render deploys every push to `main`, even if
  the GitHub Actions run on that commit fails. Mitigation in place: merge to `main` only through PRs whose CI is green.
  Possible hardening, not done: switch to Render's "After CI Checks Pass" mode.
- **Failed deploy:** Render keeps the previous version live, and nothing in GitHub turns red. Check the Render
  dashboard after merging.
- **Render free tier:** the instance sleeps after ~15 min idle, so the first request can take ~1 min. The
  filesystem is ephemeral and quotas live in memory (`quotas.py`), so counters reset on every deploy, restart or
  spin-down. 512 MB RAM: memory mode never imports `orbitra.search` / fastembed.
- **Known limitation, no LLM on Render:** no LLM key is set on Render, and Render can't reach the course proxy
  (`OPENAI_BASE_URL=http://erebe-vm29.i3s.unice.fr/v1`, university network). With no LLM variables, `config.py` falls
  back to provider `openai` with a placeholder key, the provider rejects it, and `POST /ask` with a valid key returns
  `502 Model provider error` (mapping in `api.py`; derived from the code, to confirm with one call). Still working:
  `GET /health` (200), auth (`401` without a key or with a wrong one), `GET /my-usage` with a valid key (200), `/docs`.
  **Next step:** add a cloud LLM key as a Render secret (e.g. `LLM_PROVIDER=groq` + `GROQ_API_KEY` as a secret env
  var in the dashboard). Its answers will come from a different model than local runs and evals (`azure_ai/gpt-5.4`).
  Documented in the README's Render section.
- **Public exposure:** the Render URL is on the internet. `/health` and `/docs` are public by design; `/ask` and
  `/my-usage` need a key, and quotas cap each key's spend.

## 7. Files likely touched
- `compose.stack.yml` (new)
- `.github/workflows/ci.yml` (new `config -q` step in `docker`, header comment). **No `deploy` job.**
- `README.md` (two sections; link from "Running with Docker"; remove the empty `## Running with Docker / CI` heading)
- `AI_LOG.md` (entries)
- **Not touched:** `orbitra/`, `tests/`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `compose.api.yml`,
  `requirements*.txt`, `pyproject.toml`, `docs/`.

## 8. Acceptance criteria (how we VERIFY it is done)
- [ ] `pytest` passes unchanged (no new Python, so no new test) and `ruff check .` passes.
- [ ] `git diff --stat main -- orbitra tests Dockerfile .dockerignore docker-compose.yml compose.api.yml requirements.txt requirements-dev.txt pyproject.toml docs` is empty.
- [ ] `ELASTIC_PASSWORD=x ORBITRA_API_KEYS="ci:$(printf '0%.0s' {1..64})" docker compose -f compose.stack.yml --profile tools config -q` exits 0. Without `ELASTIC_PASSWORD` it exits non-zero with `set ELASTIC_PASSWORD`; without `ORBITRA_API_KEYS`, with the `set ORBITRA_API_KEYS` message.
- [ ] `docker compose -f compose.stack.yml up -d --build`: the output shows `elasticsearch Healthy` before `api Starting`, and `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health` returns `200`.
- [ ] `docker compose -f compose.stack.yml run --rm indexer` exits 0 and prints `Done: … chunks in orbitra-dev-chunks-none-v…, 0 embedding tokens billed`.
- [ ] `curl -s -u elastic:$ELASTIC_PASSWORD http://127.0.0.1:9201/_cat/aliases/orbitra-dev-chunks-none` lists one index.
- [ ] Zero-token check that the API process really uses ES: `docker compose -f compose.stack.yml exec api python -c "import os; from orbitra.agent.rag_index import retrieve; print(os.environ['RETRIEVAL_BACKEND'], [h['source'] for h in retrieve('deployment freeze', 3)])"` prints `elasticsearch` and a non-empty list of `docs/` sources.
- [ ] Plain `docker compose up -d` (fallback) still starts only `elasticsearch` on 9200, and `docker compose -f compose.api.yml up -d --build` + `/health` = 200 still work (files unchanged).
- [x] `git grep -nP 'OPENAI_API_KEY=.+|GROQ_API_KEY=.+|ELASTIC_PASSWORD=(?!choose-one\b)[^$ "]' -- . ':!specs' ':!.env.example'` finds nothing (exit 1); `git ls-files .env` is empty. `choose-one` is the documented placeholder in the usage comments of `compose.stack.yml` and `docker-compose.yml`, so it is excluded; any other literal value still matches (checked on 2026-11-30).
- [ ] `.github/workflows/ci.yml` has no `deploy` job and no `secrets.` reference: `grep -nE "deploy:|secrets\." .github/workflows/ci.yml` prints nothing.
- [ ] On a branch push, the Actions run shows `checks` and `docker` green, including the `compose.stack.yml config -q` step.
- [ ] Breaking `compose.stack.yml` on a branch (e.g. a misspelled anchor reference) makes the `docker` job fail at the `config -q` step (optional manual check, reverted afterwards).
- [x] `curl -s https://orbitra-derinaldis-el-hlou.onrender.com/health` returns `200 {"status":"ok","version":"1.2"}` (checked on 2026-11-30).
- [ ] On Render: `curl -s -o /dev/null -w '%{http_code}' https://orbitra-derinaldis-el-hlou.onrender.com/my-usage` returns `401` (checked on 2026-11-30), and with `-H "X-API-Key: $ORBITRA_KEY"` it returns `200` (to check with a real key).
- [ ] On Render: `POST /ask` with a valid key returns the documented error (expected `502`), which confirms the known limitation. Zero tokens.
- [ ] After the PR is merged to `main`, the Render dashboard shows a new deploy for the merge commit, started automatically (no manual action), and `/health` is 200 again afterwards.

## Open questions
None.

Resolved on 2026-11-30:
- Render Auto-Deploy mode: "On Commit". Every push to `main` deploys, whatever the CI result (see Edge cases).
- Course proxy from Render: unreachable, and no other LLM key is set on Render, so `/ask` fails there (see Edge
  cases, known limitation; next step: a cloud LLM key as a Render secret).
- Stack file check in CI: yes, `config -q` step in the `docker` job.
- Deployment trigger: Render Auto-Deploy from `main`, no CI deploy job (replaces the deploy hook + GitHub
  Environment `production` decided earlier the same day).

## Assumptions
- `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS`, `ORBITRA_TEAM` and LLM settings come from the developer's shell or
  `.env`. The spec doesn't change `.env.example` (the stack-specific values are fixed in `compose.stack.yml`); if you
  want `ELASTIC_PASSWORD=` listed in `.env.example`, add it to scope.
- The official ES 9.x image ships `curl` (verified: the stack healthcheck passed).
- `ingest()` supports `embedder=None` (verified: `indexing.py:118`, and the indexer run printed `0 embedding tokens billed`).
- The Render service is already configured as in §4.2 (Docker runtime from `./Dockerfile`, Auto-Deploy from `main`,
  env vars `PORT`, `RETRIEVAL_BACKEND=memory`, `ORBITRA_API_KEYS`, `PRICE_CHAT_IN_PER_1M`, `PRICE_CHAT_OUT_PER_1M`
  only); the developer reports it live with `/health` = 200.
- The teacher accepts Render Auto-Deploy in place of the CI deploy job of the original addendum (developer's decision, 2026-11-30).
- This addendum supersedes two "out of scope" lines of `specs/containers-ci-cd.md`: "Deployment (… cloud deploy)"
  and the absence of an Elasticsearch stack. The rest of that spec still holds.
