# Spec: Per-user API keys, rate limit and token budget (Feature 7)

> Builds on module A (`specs/production-api.md`, `orbitra/agent/api.py`) and generalises LAB ticket D
> (one `ORBITRA_API_KEY`) to several users. Written with `/spec`. The developer owns every line.

## 1. Goal
Today anyone on the network can call `POST /ask`, and every call spends tokens and reads internal documents.
This feature identifies each caller with their own API key. It caps how fast each user can call (rate limit)
and how many model tokens each user can spend per day (token budget). Each user can check their own usage
and cost with `GET /my-usage`.

## 2. In scope
- Per-user API keys, sent in the `X-API-Key` header. `ORBITRA_API_KEYS` stores only the **SHA-256 hash** of each key (never the key in clear text). The server hashes the incoming key and compares it with every stored hash in constant time.
- The API refuses to start when the keys (or the quota settings) are missing or invalid. There is no default key anywhere in the code.
- A per-user rate limit on `POST /ask` (fixed 60-second window) → 429 with `Retry-After`.
- A per-user daily token budget (input + output tokens, UTC day), checked **before** `ask_fn` is called → 429 with `Retry-After`.
- Recording each run's `input_tokens` / `output_tokens` (from `AskResult`) against the caller.
- `GET /my-usage`: the caller's requests, tokens, remaining budget and cost for the current UTC day.
- An in-memory usage store and a clock, both injectable through `create_app(...)`, so tests never sleep.
- `.env.example` documents the new variables **without values**.
- `API_VERSION` bumped to `"1.2"`.

## 3. Out of scope (explicitly)
- Persistence of counters (database, Redis, file). A restart resets every counter.
- Sharing counters between several uvicorn workers or processes (one process only).
- Roles, admin endpoints, viewing other users' usage, endpoints that create or rotate keys, OAuth, JWT.
- Any change to the agent: `step2_agents_sdk.py` (including `ask()`'s `None`-on-max_turns contract), tools, prompts, RAG.
- Counting embedding tokens or reranker cost in the budget or the cost.
- Rate-limiting `GET /my-usage` or `GET /health`. CORS. Streaming.
- New dependencies.

## 4. Interfaces

### Configuration (environment, read at app startup)

| Variable | Format | Default | Invalid → |
|---|---|---|---|
| `ORBITRA_API_KEYS` | `user1:<sha256 hex of key1>,user2:<sha256 hex of key2>`. Whitespace around items is stripped. User id matches `[A-Za-z0-9_-]{1,64}`. The value is exactly 64 lowercase hex characters (`[0-9a-f]{64}`): a plaintext key is refused. User ids are unique and hashes are unique. | **none** (required) | startup fails |
| `ORBITRA_RATE_LIMIT_PER_MIN` | integer ≥ 1 | `10` | startup fails |
| `ORBITRA_TOKEN_BUDGET_PER_DAY` | integer ≥ 1 (input + output tokens) | `50000` | startup fails |
| `PRICE_CHAT_IN_PER_1M`, `PRICE_CHAT_OUT_PER_1M` | float ≥ 0, USD per 1M tokens (already used by `orbitra/search/settings.py`) | `0` | startup fails |

An entry is split on the **first** `:` (a hash never contains `:`). A startup error message names the variable, the entry's
position and the problem (e.g. "ORBITRA_API_KEYS: entry #2: not a SHA-256 hex digest"). It **never contains a hash or key
value, nor the user part of an entry**: a key pasted in the wrong order (`<key>:alice`) matches the user-id pattern, so
echoing the user part could print a key.

### HTTP

Check order for `POST /ask`:
1. auth → 401
2. rate limit → 429
3. token budget → 429
4. count the request (rate window and day)
5. body validation → 422
6. `ask_fn`
7. record tokens

Steps 1–4 run in a FastAPI dependency, which is resolved before the body is validated. This is why a 422 still counts as a request.
Exception: FastAPI decodes a JSON body *before* it runs any dependency. A body that is not valid JSON therefore gets
422 before auth, even without a key, and is not counted. It never reaches the model (known limit, see §9).
Steps 2–4 run with no `await` in between, so checking and counting are atomic. A request refused at step 2 or 3 is never counted (see §9).

| Interface | Input | Output | Errors |
|---|---|---|---|
| `GET /health` | none (public) | 200 `{"status": "ok", "version": "1.2"}` | none. Needs no key and never touches the store. |
| `POST /ask` | header `X-API-Key`, body `{"question": str}` | 200 `AskResponse` (unchanged) | **401** `{"detail": "Invalid or missing API key."}`, the same text for a missing, empty, wrong or non-ASCII key, with header `WWW-Authenticate: ApiKey`. · **429** `{"detail": "Rate limit exceeded."}` + `Retry-After: <int s>`. · **429** `{"detail": "Token budget exhausted."}` + `Retry-After: <int s>`. · 422 / 502 / 504 / 500 unchanged from module A. |
| `GET /my-usage` | header `X-API-Key` | 200, see below | **401** (same body as above). Not rate-limited and not counted. |

`Retry-After` is a whole number of seconds, rounded **up**, and at least 1:
- rate limit: seconds until the caller's current 60 s window ends;
- budget: seconds until the next UTC midnight.

`GET /my-usage` body (the caller only, for the current UTC day):
```json
{
  "user": "alice",
  "day": "2026-11-28",
  "requests": 3,
  "input_tokens": 300,
  "output_tokens": 60,
  "tokens_used": 360,
  "token_budget": 50000,
  "remaining_tokens": 49640,
  "cost_usd": 0.00042
}
```
- `remaining_tokens = max(0, token_budget - tokens_used)`. It is never negative, even after an overshoot.
- `cost_usd = orbitra.search.cost.cost_usd(QuestionUsage(input_tokens=..., output_tokens=...), price_in, price_out, 0)` over the day's totals.

### Python (`orbitra/agent/api.py`, plus a new `orbitra/agent/quotas.py`)
- `parse_api_keys(raw: str | None) -> dict[str, str]` (user → sha256 hex) raises `ValueError` with a value-free message. Pure and unit-testable.
- `QuotaSettings` (frozen dataclass): `api_keys`, `rate_limit_per_min`, `token_budget_per_day`, `price_in`, `price_out`. `QuotaSettings.from_env()` raises `ValueError`.
  `api_keys` holds user → sha256 hex. Its `repr` **must not** show the hashes (e.g. `field(repr=False)`).
- `Clock = Callable[[], float]` returns epoch seconds (default `time.time`). It is wall-clock time because days are UTC.
- `UsageStore` (in-memory, default `InMemoryUsageStore`). Its operations are: check the rate window (`rate_retry_after`, which returns `None` or the `Retry-After` seconds and counts nothing), count a request in the rate window and the day (`count_request`), get a user's day usage (`day_usage`), and add tokens (`add_tokens`). The check and the count are separate so the budget check can run between them. They are called in sequence with no `await`, which keeps them atomic (see §9).
  All counters are keyed by (user, UTC day) or (user, window start), so a new day or window starts from zero without a background job.
- `create_app(ask_fn=None, *, settings: QuotaSettings | None = None, store: UsageStore | None = None, clock: Clock | None = None) -> FastAPI`.
  - If `settings` is `None`, it is loaded by `QuotaSettings.from_env()` **in the app lifespan startup**. On `ValueError` the startup raises and uvicorn exits with a non-zero code.
  - If `settings` is given (tests), it is used as is.
  - Importing `api.py` never needs the env (module-level `app = create_app()` stays).
- Key lookup: the incoming key is hashed (`hashlib.sha256` of its UTF-8 bytes, hex digest), and the digest is compared with `hmac.compare_digest` (on bytes) against **every** stored hash, without stopping at the first match. The time taken therefore does not depend on which user matched or how many keys are configured.
- The exported `router` used without `create_app` (no settings on `app.state`) **fails closed**: `/ask` and `/my-usage` return 500 `{"detail": "Internal error"}` and never call the model. `/health` still works.

## 5. Constraints
- Everything goes through the agent: `ask()` in `orbitra.agent` / `POST /ask`. `default_ask` and `step2_agents_sdk.py` are unchanged.
- Dependencies: none added. Use the standard library (`hmac`, `time`, `datetime`, `math`, `dataclasses`), FastAPI and pydantic. `orbitra.search.cost` is reused for the price.
- Security:
  - There is no default key and no example key in the code, the tests' fixtures, `.env.example` or the docs. Test keys are generated in the tests (e.g. `secrets.token_urlsafe(32)`) or are obviously fake constants that live only in `tests/`.
  - Keys, their hashes and the `X-API-Key` header are **never logged** and never appear in a response, an exception message or a `repr`. Logs may contain the user id (e.g. on 429).
  - A 401 body never says whether the key was missing or wrong, and never says which users exist.
  - `/my-usage` only ever returns the caller's own data.
  - Tests **never disable auth globally** (no env flag, no "test mode", no dependency override that skips the check). They configure keys and send the header.
- Cost: the budget is checked before `ask_fn` is called. Tests make zero model calls (fake `ask_fn`, conftest network guard). One manual real call at the end, approved by the developer.
- Concurrency: one process and one event loop. The rate check-and-count does not `await` in the middle, so it is atomic. The budget can be overshot by concurrent in-flight runs of the same user (accepted, see §6).

## 6. Edge cases
- No `X-API-Key` header, `X-API-Key: ""`, a wrong key, the right key with an extra space, or a valid key of *another* user's length but wrong content → the same 401 body. `ask_fn` is not called and nothing is counted.
- A valid key with surrounding whitespace in the header: the app does no stripping of its own. Under uvicorn, though,
  the HTTP parser strips surrounding whitespace from header values before the app sees them, so the key authenticates.
  The spec makes no promise of a 401 here (see §9). The offline tests only show that the app does not strip.
- A non-ASCII header value → 401, not 500.
- Sending the stored hash itself as `X-API-Key` → 401 (the hash is not a credential).
- A body that is not valid JSON → 422 before auth (with or without a key), not counted, no model call (see §9).
- `ORBITRA_API_KEYS` unset, empty, only commas, `alice` with no `:`, an empty user, an empty key, a key < 32 chars, a duplicate user, a duplicate hash, a hash and user in swapped order (`<hash>:alice`), or a value that is not exactly 64 lowercase hex characters (a plaintext key, 63 or 65 chars, uppercase hex, a non-hex or non-ASCII char, whitespace, a `:`) → the startup fails with a message that contains neither a value nor a user part.
- `ORBITRA_RATE_LIMIT_PER_MIN=0`, `-1` or `abc`, and the same for the budget → the startup fails.
- Rate limit at N=10: the 10th request in the window → passes; the 11th → 429 with `Retry-After` = seconds to the window end. After the clock is advanced past the window end, the next request passes.
- Rate limits are per user: alice being limited does not affect bob.
- A 429 (rate or budget) is **not** counted as a request and does not use the rate window.
- 422 / 502 / 504 / 500 on an authenticated call **are** counted as requests.
- 504 (`ask_fn` returns `None`) and 502 (`UpstreamError`) record **0 tokens** (the run's usage is not available; a known limit, see the decisions in §9).
- Budget: `tokens_used ≥ budget` → 429 before `ask_fn` (the fake records no call). `tokens_used = budget - 1` → the call is allowed, and the run may push the total over the budget. The overshoot is recorded, and the next call → 429.
- Day boundary: usage recorded at 23:59:59 UTC; after the clock moves to 00:00:00 UTC the next day, `/my-usage` shows 0 and the budget is available again. The budget `Retry-After` at 23:59:59.2 → 1.
- A run that crosses UTC midnight: the request is counted on the day it started (day 1), and its tokens on the day it
  finished (day 2), because the clock is read again when the tokens are recorded (see §9).
- `/my-usage` for a user with no calls today → every counter is 0, `remaining_tokens = budget`, `cost_usd = 0.0`.
- `/my-usage` never increments `requests` and is never refused with 429, even when the user is rate-limited or over budget.
- Prices of 0 (default) → `cost_usd = 0.0`.
- Two apps from `create_app(...)` with separate stores share no counters.

## 7. Files likely touched
- `orbitra/agent/quotas.py` (new): key parsing, `QuotaSettings`, `UsageStore`, `InMemoryUsageStore`, clock type.
- `orbitra/agent/api.py`: auth/quota dependency, `/my-usage`, lifespan check, `create_app` signature, `API_VERSION = "1.2"`, module docstring.
- `tests/test_quotas.py` (new): parsing, auth, rate limit, budget, `/my-usage`, startup refusal, with a fake clock.
- `tests/test_api.py`: only the `client_for` helper changes. It configures the hash of a test key and sends the key in `X-API-Key` (decisions in §9). No assertion is changed.
- `.env.example`: `ORBITRA_API_KEYS=`, `ORBITRA_RATE_LIMIT_PER_MIN=`, `ORBITRA_TOKEN_BUDGET_PER_DAY=`, with a comment and no values.
- README (API keys and quotas, cost notes) and `.env.example` (key format, commented chat prices): only those lines.
- `CLAUDE.md` only if the run instructions change (they should not).

## 8. Acceptance criteria (how we VERIFY it is done)
Each line is a command or a precise observable behaviour.
- [ ] `pytest` passes, including new tests in `tests/test_quotas.py` for:
  - every 401 case in §6 (all with an identical body, and `ask_fn` not called);
  - the right key → 200;
  - every invalid `ORBITRA_API_KEYS` / limit / budget value → `ValueError` whose message does not contain the value; a plaintext key in the config is rejected;
  - the startup refusal: `with TestClient(create_app(fake))` raises when `ORBITRA_API_KEYS` is unset (via `monkeypatch.delenv`);
  - the rate limit: the N+1th call → 429 with the exact body and an integer `Retry-After`; it passes again after advancing the fake clock; users are isolated;
  - the budget: 429 before `ask_fn` once used ≥ budget; overshoot allowed once; reset at UTC midnight; `Retry-After` to midnight;
  - `/my-usage`: exact JSON after a few fake runs (tokens summed, cost with non-zero test prices, `remaining_tokens` clamped at 0), 401 without a key, not counted, not limited;
  - 422/502/504 counted as requests with 0 tokens recorded for 502/504;
  - `/health` without a key → 200 and the store untouched;
  - the bare `router` without settings → 500 on `/ask`, and the fake not called.
- [ ] No test uses `time.sleep` or `asyncio.sleep` for quotas. Every time movement goes through the injected clock.
- [ ] A test captures the logs (`caplog`) during 401, 429, 502 and 500 and asserts that neither the test key nor its hash appears in any record or response.
- [ ] `grep -rn "ORBITRA_API_KEYS" orbitra/` shows no default value. `git grep -nE "token_urlsafe|[A-Za-z0-9_-]{32,}" -- orbitra/ .env.example` finds no key literal.
- [ ] `ruff check .` passes (including bandit `S` rules).
- [ ] Without `ORBITRA_API_KEYS`: `uvicorn orbitra.agent.api:app` exits with a non-zero code and a message naming the variable, without starting to serve.
- [ ] With keys set: `curl -s http://127.0.0.1:8000/health` → 200. `curl -s -o /dev/null -w "%{http_code}" -X POST http://127.0.0.1:8000/ask -H "Content-Type: application/json" -d '{"question":"abc"}'` → `401`. `curl -s http://127.0.0.1:8000/my-usage -H "X-API-Key: <key>"` → 200 with zeros.
- [ ] One manual real call, approved by the developer: `POST /ask` with a valid key → 200, then `/my-usage` shows `requests: 1` and the same `input_tokens`/`output_tokens` as the `/ask` response.
- [ ] `git diff --stat` touches only the files in §7 (plus this spec).

## 9. Open questions
- None

### Decisions (resolved with the developer)
- **Existing tests in `tests/test_api.py`:** this is a requirement change. Only the `client_for` helper is updated: it passes a `QuotaSettings` with a generated test key (high limits) and sends `X-API-Key` on every request. No assertion is touched. Auth is never disabled.
- **Tokens lost on 504/502:** a known limit. These runs record 0 tokens. Carrying partial usage out of `ask()`/`default_ask` is left to a later iteration (it touches `step2_agents_sdk.py`, which is out of scope here).
- **Budget overshoot:** accepted for now. Concurrent in-flight runs of one user may all pass the budget check. A per-user concurrency cap is the next step, not part of this feature.
- **`API_VERSION` assertion in `tests/test_api.py`:** it asserted `"1.1"`; the bump to `"1.2"` is a requirement change, so that one literal is updated (the only assertion touched).
- **A budget 429 is not counted (check order):** the first draft of §4 counted the request *before* the budget check, which contradicted §6 ("a 429, rate or budget, is not counted and does not use the rate window"). We follow §6. A refused request never reached the model, so counting it would charge the caller and use up their rate window for a call that was never served. Over-budget clients that retry would also lock themselves out of the rate window and keep going. The budget check therefore runs before the count. The rate limit still runs first, so when both are exceeded the caller gets "Rate limit exceeded." As a result the store exposes a check (`rate_retry_after`) and a count (`count_request`), called one after the other with no `await`, instead of one check-and-count operation.
- **Single-key LAB ticket D:** `ORBITRA_API_KEYS` replaces the singular `ORBITRA_API_KEY`. The singular variable is not read.

### Decisions after the code review
- **Startup messages name the entry, not the user:** a key pasted in the wrong order (`<key>:alice`) passes the
  user-id pattern, since generated keys use the same characters. Messages therefore say "entry #N" and never echo the user part.
- **Non-ASCII keys are refused at startup:** Starlette decodes header values as latin-1 and the comparison is on UTF-8
  bytes, so a non-ASCII key could never authenticate.
- **Non-JSON body → 422 before auth (known limit):** FastAPI decodes the JSON body before it runs dependencies. Such a
  request gets 422 even without a key, is not counted, and never reaches the model. Moving auth into middleware to
  fix this is left for later.
- **Whitespace around the header value:** uvicorn's HTTP parser strips it before the app sees it, so the app cannot
  return 401 for it. The spec no longer promises it. The offline tests only show that the app does no stripping of its own.
- **A run crossing UTC midnight (known limit):** the request is counted on day 1 and its tokens on day 2. This is harmless:
  each day's numbers stay correct for the work recorded on that day.
- **`QuotaSettings` is not hashable (won't fix):** it is a frozen dataclass with a `dict` field, so `hash()` raises
  `TypeError`, and the dict itself can still be changed in place. Nothing hashes it or changes it, so this is left as is.

## 10. Assumptions
- `AskResult` already carries `input_tokens` and `output_tokens` summed over every turn of the run by the SDK (read in `api.py` / `orbitra/search/cost.py`). The budget uses `input_tokens + output_tokens`.
- `cost_usd()` in `orbitra/search/cost.py` is pure and safe to import from the API (no env and no network at import). The prices are read directly from `PRICE_CHAT_IN_PER_1M` / `PRICE_CHAT_OUT_PER_1M` and not via `load_settings()` (which needs the Elasticsearch settings).
- FastAPI resolves route dependencies before it validates the request body, so the auth and quota dependency runs before a 422. If this turns out to be wrong, it is reported and 422s are left uncounted (the developer is told).
- The FastAPI lifespan runs under uvicorn and under `with TestClient(app):`, but not under a bare `TestClient(app)`. This is why tests that pass `settings=` explicitly need no env.
- The user id (not the key) may appear in logs.
- The existing `AskRequest`, `AskResponse`, `ToolCall`, `MAX_OUTPUT_CHARS`, the 422/502/504/500 behaviour and its messages are kept as specified in `specs/production-api.md`.

### Decisions: hashed keys (professor's requirement)
- **Keys are never stored in clear text:** `ORBITRA_API_KEYS` holds `user:<sha256 hex of the key>`. The server hashes
  the incoming `X-API-Key` and compares the digest with every stored hash (`hmac.compare_digest`, no early exit).
  This moves "storing hashed keys" from §3 (out of scope) to §2.
- **Plain SHA-256, no salt or KDF:** the keys are random 256-bit secrets, not passwords chosen by people, so a
  dictionary or brute-force attack on a leaked hash is not feasible. A slow KDF would only add latency to each request.
- **Key strength can no longer be checked at startup** (the 32-character minimum is gone): the server only sees the hash.
  The README tells users to generate keys with `secrets.token_urlsafe(32)`.
- **`token_urlsafe` rather than `token_hex`:** a `token_hex(32)` key is 64 lowercase hex characters, the same shape as a hash.
  If it were pasted in clear text it would pass validation and then never authenticate. A `token_urlsafe(32)` key (43 chars) is always refused.
- **Test helpers:** a requirement change. The helpers generate a key, store its hash and send the key. No assertion is weakened.
  The tests that read the env now expect hashes, and the old "a key may contain `:`" case is gone because a hash cannot contain one.
