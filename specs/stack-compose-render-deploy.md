# Spec: Full-stack Compose (Elasticsearch + API) and Render deployment (Feature 9 addendum)

> Written with `/spec` on 2026-11-30, as an addendum to `specs/containers-ci-cd.md` (required by the teacher).
> You own every line: if you cannot defend a line, delete it.

## 1. Goal
(1) One command starts the whole local stack: Elasticsearch, plus the API using the Elasticsearch retrieval
backend. The API waits for Elasticsearch to be healthy, and one documented one-shot command indexes `docs/`.
(2) Every push to `main` that passes CI deploys the API (memory retrieval mode) to a Render free web service
built from the existing `Dockerfile`, and CI checks that the public `/health` answers 200.

## 2. In scope
- **New `compose.stack.yml`** with the top-level `name: orbitra-stack` and three services:
  `elasticsearch`, `api` (`RETRIEVAL_BACKEND=elasticsearch`, `depends_on: elasticsearch: condition: service_healthy`),
  and `indexer` (profile `tools`, one-shot `python -m orbitra.search.ingest`).
- Retrieval settings for the stack: `SEARCH_MODE=bm25`, `EMBED_PROVIDER=none` (zero tokens, no model download).
- **New `deploy` job in `.github/workflows/ci.yml`**: runs only on a push to `main`, `needs: [checks, docker]`,
  bound to the GitHub Environment `production`. It POSTs the Render deploy hook from the **environment secret**
  `RENDER_DEPLOY_HOOK_URL`, then polls `${{ vars.RENDER_URL }}/health` until 200.
- **New step in the existing `docker` CI job**: `docker compose -f compose.stack.yml --profile tools config -q` with
  dummy values, so a broken stack file turns CI red at zero cost (no container started).
- On Render, `/ask` uses the **Groq fallback** (`LLM_PROVIDER=groq`, `GROQ_API_KEY`, `GROQ_MODEL` set in the dashboard),
  because Render can't reach the course proxy.
- README: a "Full stack with Elasticsearch" section (up, index, check, down) and a "Deploy to Render" section
  (one-time dashboard setup, GitHub secret and variable, the known limitation of the `/health` check).
- `AI_LOG.md` entries for this addendum (project convention).

## 3. Out of scope (explicitly)
- **Any change to `orbitra/` or to existing files under `tests/`.** This includes making `/health` return a commit
  SHA or check Elasticsearch, and catching ES errors in `rag_search`.
- Any change to `Dockerfile`, `.dockerignore`, `docker-compose.yml` (stays the fallback ES), `compose.api.yml`
  (stays the API alone in memory mode), `requirements*.txt`, `pyproject.toml`.
- Elasticsearch on Render or any other hosted ES. The deployed API runs in memory mode only.
- A least-privilege ES user or role, TLS, or ES API keys for the local stack (it uses the `elastic` superuser, local only).
- Vector, hybrid or rerank modes in the stack, embedding caches, `GATE_THRESHOLD` calibration.
- Auto-indexing on `up` (an init service the API depends on).
- `render.yaml` (Render Blueprint), Render API key / deploy-status polling, a registry push (GHCR or Docker Hub),
  staging environments, rollbacks, or deploying from branches other than `main`.
- Model calls in CI (the deploy job never calls `/ask`), and new GitHub Actions beyond `actions/checkout@v4` /
  `actions/setup-python@v5` (the deploy job uses only `curl` from the runner).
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
| `ORBITRA_RATE_LIMIT_PER_MIN`, `ORBITRA_TOKEN_BUDGET_PER_DAY`, `PRICE_CHAT_*` | `quotas.py` | optional, from `.env` | optional, dashboard |
| `LLM_PROVIDER`, `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `LLM_TIMEOUT_S`, `LLM_MAX_RETRIES` (or the Groq/Azure/Anthropic equivalents) | `config.py`, only on `POST /ask` | from `.env` via `env_file` (`required: false`) | dashboard: `LLM_PROVIDER=groq`, `GROQ_API_KEY`, `GROQ_MODEL` (optional, default `openai/gpt-oss-20b`), optional `LLM_TIMEOUT_S` / `LLM_MAX_RETRIES`. No `OPENAI_*` (the course proxy is unreachable from Render) |
| `ELASTIC_PASSWORD` | ES container only | `${ELASTIC_PASSWORD:?set ELASTIC_PASSWORD}` | n/a |
| `PORT` | Render's router (not the app) | n/a | `8000` (matches the image's `CMD … --port 8000`) |

Values set under `environment:` in `compose.stack.yml` override the same keys coming from `env_file: .env`, so a
lab-cluster `ES_URL` or `ES_API_KEY` in `.env` can't leak into the stack. `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS`
and `ORBITRA_TEAM` are interpolated from the shell or from `.env` (Compose reads it for interpolation; it's gitignored).

### 4.2 Commands and files

| Interface | Input | Output | Errors |
|-----------|-------|--------|--------|
| `docker compose -f compose.stack.yml up -d --build` | env `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS` (shell or `.env`) | ES starts. Its healthcheck `curl -fsS -u elastic:$$ELASTIC_PASSWORD "http://localhost:9200/_cluster/health?wait_for_status=yellow&timeout=5s"` (interval 10s, timeout 10s, retries 30, start_period 60s) turns healthy. Only then does `api` start; its existing Dockerfile `HEALTHCHECK` turns healthy and `GET http://127.0.0.1:8000/health` returns 200 | Compose refuses to start, with the `:?` message, if `ELASTIC_PASSWORD` or `ORBITRA_API_KEYS` is unset. If ES never becomes healthy, `api` stays in `Created` and `up` reports `dependency failed to start`. API exits non-zero on an invalid `ORBITRA_API_KEYS` (existing behaviour) |
| `docker compose -f compose.stack.yml run --rm indexer` | same ES env as `api` (shared through a YAML anchor `x-es-env`); no `ORBITRA_API_KEYS` | Waits for ES healthy, runs `python -m orbitra.search.ingest` against `/app/docs` baked into the image, prints `N chunks from M documents…` then `Done: N chunks in orbitra-<team>-chunks-none-vK, 0 embedding tokens billed`, and exits 0. The alias `orbitra-<team>-chunks-none` points to the new version; versions beyond `INDEX_KEEP_VERSIONS` (2) are deleted | Exit non-zero with the ES client error if ES is unreachable or credentials are wrong. Never starts on a plain `up` (profile `tools`) |
| `indexer` service definition | — | `build: .` + `image: orbitra-api` (same image as `api`, so `run` works even before `up`), `profiles: [tools]`, `restart: "no"`, `healthcheck: disable: true` (the image HEALTHCHECK probes :8000, which the indexer never opens), no ports | — |
| `elasticsearch` service definition | — | Same image/env as `docker-compose.yml` (`${ES_VERSION:-9.5.3}`, single-node, basic licence, security on, HTTP SSL off, `-Xms1g -Xmx1g`). Port `127.0.0.1:9201:9200`. Named volume `esdata` (namespaced as `orbitra-stack_esdata` by the project name) | — |
| `api` service definition | — | `build: .`, `image: orbitra-api`, `env_file: [{path: .env, required: false}]`, `environment:` = `x-es-env` + `RETRIEVAL_BACKEND=elasticsearch` + `ORBITRA_API_KEYS`, port `127.0.0.1:8000:8000`, `depends_on: {elasticsearch: {condition: service_healthy}}` | — |
| `docker compose -f compose.stack.yml down` (`-v` to also drop the index volume) | — | Stops the stack; the fallback ES and `compose.api.yml` are untouched (different project name) | — |
| New step in the `docker` job, before `Build image` | env `ELASTIC_PASSWORD: ci-dummy`, `ORBITRA_API_KEYS: ci:<64 × "0">` (dummy, not secrets) | `docker compose -f compose.stack.yml --profile tools config -q` exits 0. `--profile tools` makes the `indexer` service part of the validated model, not just `elasticsearch` and `api` | Invalid YAML, an unknown key, a broken anchor or a missing required variable → non-zero exit, job red |
| `deploy` job in `.github/workflows/ci.yml` | `needs: [checks, docker]`; `if: github.event_name == 'push' && github.ref == 'refs/heads/main'`; `environment: {name: production, url: "${{ vars.RENDER_URL }}"}`; `timeout-minutes: 15`; `concurrency: {group: render-deploy, cancel-in-progress: false}`; env `HOOK: ${{ secrets.RENDER_DEPLOY_HOOK_URL }}`, `RENDER_URL: ${{ vars.RENDER_URL }}`; no checkout | Step 1: fail fast if `HOOK` or `RENDER_URL` is empty, naming which one to set (never printing values). Step 2: `curl -sS -X POST "$HOOK" -o /dev/null -w '%{http_code}'`; 2xx → continue, printing only the status code. Step 3: poll `curl -s -o /dev/null -w '%{http_code}' --max-time 30 "$RENDER_URL/health"` every 10s for up to 600s; first 200 → print elapsed seconds, exit 0 | Missing secret or variable → exit 1 with an explicit message. Hook non-2xx → exit 1 with the status code only (no body, no URL). No 200 within 600s → exit 1 with the last status code. Skipped (not failed) on other branches and when `checks` or `docker` fails |
| Workflow header comment | — | Updated: "zero model calls; only the `deploy` job (main only, environment `production`) uses a secret, the environment secret `RENDER_DEPLOY_HOOK_URL`" | — |
| Render web service (manual, documented in README) | GitHub repo, branch `main` | Runtime **Docker**, Dockerfile `./Dockerfile`, context `.`, instance **Free**, Health Check Path `/health`, **Auto-Deploy: Off** (deploys only come from the hook, after CI passes). Env vars in the dashboard: `PORT=8000`, `RETRIEVAL_BACKEND=memory`, `ORBITRA_API_KEYS`, `LLM_PROVIDER=groq` + `GROQ_API_KEY` (+ optional `GROQ_MODEL`), optional quota vars | Missing `ORBITRA_API_KEYS` → the container exits, the Render deploy fails, and the CI poll times out (red) |
| GitHub configuration (manual) | — | Settings → Environments → create **`production`**, with deployment branches restricted to `main`. **Environment secret** `RENDER_DEPLOY_HOOK_URL` (in `production`, not repo level) = Render → Settings → Deploy Hook (`gh secret set RENDER_DEPLOY_HOOK_URL --env production`). Repo variable `RENDER_URL` = `https://<service>.onrender.com` (no trailing slash) | Environment missing → GitHub creates an empty `production` on the first run, the secret is empty, and the job fails fast with "set RENDER_DEPLOY_HOOK_URL" |

## 5. Constraints
- Everything goes through the agent: both the stack and Render run the existing `orbitra.agent.api:app`
  image unchanged. Indexing reuses `orbitra.search.ingest` as is.
- Dependencies: none added. The ES healthcheck uses the `curl` shipped in the official ES image; the deploy job
  uses the runner's `curl`.
- Security:
  - No secret in any file: `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS` and the LLM keys come from the shell or the
    gitignored `.env` (local), the Render dashboard (prod), or GitHub Secrets (`RENDER_DEPLOY_HOOK_URL`). `.env` is
    never committed and never copied into the image (`.dockerignore` unchanged).
  - The deploy hook URL is a credential (anyone holding it can trigger deploys). It's referenced only as
    `${{ secrets.RENDER_DEPLOY_HOOK_URL }}` through an env var, never echoed, and the response body is discarded.
  - The workflow keeps `permissions: contents: read`. The deploy job runs only on `push` to `main`, never on
    `pull_request`, so fork PRs can't reach the secret.
  - `RENDER_DEPLOY_HOOK_URL` is an **environment secret** of `production`: only jobs that declare
    `environment: production` can read it (not `checks` nor `docker`), and the environment's branch rule
    (`main` only) is a second guard on top of the job's `if:`. Every deploy is listed under the repo's Environments page.
  - Local stack shortcuts, documented as not production-grade: plain HTTP to ES and the `elastic` superuser.
    Both ports (8000, 9201) are bound to `127.0.0.1` only.
- Cost: zero model calls and zero embedding tokens in the stack (`bm25` + `none`) and in CI. Render free tier
  costs $0. The `config -q` CI step starts nothing. `/ask` on Render spends tokens from the Groq key set in the
  dashboard, with the existing per-user quotas.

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
- **Port clashes:** `compose.api.yml` and the stack both use `127.0.0.1:8000`, so only one runs at a time (README note).
  The fallback ES (9200) and the stack ES (9201) can coexist.
- **Not enough RAM for ES (≈2 GB):** ES is killed or never becomes healthy, and `up` fails with a dependency error;
  the README states the requirement.
- **Render free tier:** the instance sleeps after ~15 min idle, so the first request (including the CI poll) can
  take ~1 min. The 600 s poll window covers the build plus the cold start. The filesystem is ephemeral and quotas
  live in memory (`quotas.py`), so counters reset on every restart or spin-down. 512 MB RAM: memory mode never
  imports `orbitra.search` / fastembed.
- **Known limitation of the deploy check:** Render keeps serving the previous instance while it builds, and
  `/health` returns a constant `{"status":"ok","version":API_VERSION}`. A 200 can therefore come from the OLD
  version. The job proves the hook was accepted and the service is up, not that the new commit is live. A
  failed Render build is visible in the Render dashboard, not in CI. This is documented in the README and in a
  comment on the job.
- **Known limitation, LLM on Render:** Render can't reach the course proxy (`OPENAI_BASE_URL=http://erebe-vm29.i3s.unice.fr/v1`,
  university network). On Render, `/ask` works only through the Groq fallback (`LLM_PROVIDER=groq` + `GROQ_API_KEY` in
  the dashboard), so its answers come from a different model than local runs and evals (`azure_ai/gpt-5.4`). If the
  Groq vars aren't set, `/ask` returns 500 (existing behaviour: LLM config is read per request), while `/health` and
  the CI deploy check are unaffected. Documented in the README's Render section.
- **Two quick pushes to `main`:** `concurrency: render-deploy` serialises the deploy jobs (no cancellation).
- **Secret or variable not configured yet** (e.g. a teammate's fork): the deploy job fails with an explicit
  "set RENDER_DEPLOY_HOOK_URL / RENDER_URL" message. Only on `main` pushes.

## 7. Files likely touched
- `compose.stack.yml` (new)
- `.github/workflows/ci.yml` (new `deploy` job bound to `production`, new `config -q` step in `docker`, header comment)
- `README.md` (two sections; link from "Running with Docker / CI")
- `AI_LOG.md` (entries)
- **Not touched:** `orbitra/`, `tests/`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `compose.api.yml`,
  `requirements*.txt`, `pyproject.toml`, `docs/`.

## 8. Acceptance criteria (how we VERIFY it is done)
- [ ] `pytest` passes unchanged (no new Python, so no new test) and `ruff check .` passes.
- [ ] `git diff --stat main -- orbitra tests Dockerfile .dockerignore docker-compose.yml compose.api.yml requirements.txt requirements-dev.txt pyproject.toml docs` is empty.
- [ ] `ELASTIC_PASSWORD=x ORBITRA_API_KEYS="ci:$(printf '0%.0s' {1..64})" docker compose -f compose.stack.yml config -q` exits 0. Without `ELASTIC_PASSWORD` it exits non-zero with `set ELASTIC_PASSWORD`; without `ORBITRA_API_KEYS`, with the `set ORBITRA_API_KEYS` message.
- [ ] `docker compose -f compose.stack.yml up -d --build`. Then `docker compose -f compose.stack.yml ps` shows `elasticsearch` healthy before `api` started (`docker compose -f compose.stack.yml events` / `ps` timestamps), and `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health` returns `200`.
- [ ] `docker compose -f compose.stack.yml run --rm indexer` exits 0 and prints `Done: … chunks in orbitra-dev-chunks-none-v…, 0 embedding tokens billed`.
- [ ] `curl -s -u elastic:$ELASTIC_PASSWORD http://127.0.0.1:9201/_cat/aliases/orbitra-dev-chunks-none` lists one index.
- [ ] Zero-token check that the API process really uses ES: `docker compose -f compose.stack.yml exec api python -c "import os; from orbitra.agent.rag_index import retrieve; print(os.environ['RETRIEVAL_BACKEND'], [h['source'] for h in retrieve('deployment freeze', 3)])"` prints `elasticsearch` and a non-empty list of `docs/` sources.
- [ ] Plain `docker compose up -d` (fallback) still starts only `elasticsearch` on 9200, and `docker compose -f compose.api.yml up -d --build` + `/health` = 200 still work (files unchanged).
- [ ] `git grep -nE "onrender.com/deploy|srv-[a-z0-9]+\?key=|OPENAI_API_KEY=.+|ELASTIC_PASSWORD=[^$ ]" -- . ':!specs'` finds no secret; `git ls-files .env` is empty.
- [ ] On a feature-branch push, the Actions run shows `checks` and `docker` green (including the `compose.stack.yml config -q` step) and `deploy` **skipped**.
- [ ] Breaking `compose.stack.yml` on a branch (e.g. a misspelled anchor reference) makes the `docker` job fail at the `config -q` step (optional manual check, reverted afterwards).
- [ ] On a push to `main` (merge of the PR), `deploy` runs after `checks` and `docker` in the `production` environment, logs the hook's HTTP status (2xx) and `/health returned 200 after Ns`, and is green. The hook URL never appears in the log (masked or absent). The repo's Environments page lists the deployment with the `RENDER_URL` link.
- [ ] `gh secret list --env production` lists `RENDER_DEPLOY_HOOK_URL`, and `gh secret list` (repo level) does not.
- [ ] With `RENDER_DEPLOY_HOOK_URL` temporarily removed, a `main` push makes `deploy` fail with the explicit "set RENDER_DEPLOY_HOOK_URL" message (optional manual check).
- [ ] `curl -s https://<service>.onrender.com/health` returns `{"status":"ok",…}`, and the Render dashboard shows the deploy for the merged commit, triggered by "Deploy hook".

## Open questions
None. Resolved on 2026-11-30:
- Course proxy from Render: unreachable. `/ask` on Render uses the Groq fallback (see Edge cases, known limitation).
- Stack file check in CI: yes, `config -q` step in the `docker` job.
- GitHub Environment: yes, `production`, with `RENDER_DEPLOY_HOOK_URL` as an environment secret (no required reviewers).

## Assumptions
- `ELASTIC_PASSWORD`, `ORBITRA_API_KEYS`, `ORBITRA_TEAM` and LLM settings come from the developer's shell or
  `.env`. The spec doesn't change `.env.example` (the stack-specific values are fixed in `compose.stack.yml`); if you
  want `ELASTIC_PASSWORD=` listed in `.env.example`, add it to scope.
- The official ES 9.x image ships `curl` (used by the existing ES ecosystem healthchecks).
- `ingest()` supports `embedder=None` (verified: `indexing.py:118`, `dims = embedder.dims if embedder else None`).
- Render's Docker runtime builds from the repo's `Dockerfile` at the commit on `main`, routes to `$PORT`, and its
  deploy hook accepts an unauthenticated `POST` (the URL carries the key). The free instance has 512 MB RAM and
  sleeps after inactivity.
- The repo stays on GitHub with Actions enabled; `main` is the default branch and PR merges are pushes to it.
- This addendum supersedes two "out of scope" lines of `specs/containers-ci-cd.md`: "Deployment (… cloud deploy)"
  and the absence of an Elasticsearch stack. The rest of that spec still holds.
