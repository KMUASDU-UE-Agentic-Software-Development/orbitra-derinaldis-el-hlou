# Spec: Production-ready `POST /ask` (module A)

> Source: `orbitra/agent/api.py` TODO 5.1–5.6 and `LAB.md` lab 2. Written with `/spec`; the developer owns every line.

## 1. Goal
The session-4 `POST /ask` only works on a developer laptop. Make it safe to deploy: reject invalid input
before any model call, return honest status codes (422 / 502 / 504 / 500), never leak internals, and make
the whole API testable offline with an injected fake agent.

## 2. In scope
- Input validation on `question` (TODO 5.1).
- A generic 500 for any unexpected exception, with details in the server log only (TODO 5.2).
- `default_ask()`: runs the real agent and turns provider failures into `UpstreamError` → 502, separate from 504 for max_turns (TODO 5.3).
- `create_app(ask_fn=None)` app factory; the module-level `app` comes from `create_app()` (TODO 5.4).
- `GET /health` returns the API version and never calls the model (TODO 5.5).
- `tests/test_api.py` with FastAPI `TestClient` and a fake `ask_fn`, no network (TODO 5.6).

## 3. Out of scope (explicitly)
- Streaming responses (SSE) and CORS configuration.
- API key authentication (ticket D).
- Rate limiting and quotas.
- Any change to the agent: `step2_agents_sdk.py`, tools, prompts, RAG.

## 4. Interfaces

**`POST /ask`** body `{"question": str}`

| Case | Status | Body |
|------|--------|------|
| Success | 200 | `AskResponse` (unchanged): `answer`, `tool_calls[{tool, arguments, output≤500 chars}]`, `model_calls`, `input_tokens`, `output_tokens` |
| `question` missing, not a string, blank/whitespace-only, or < 3 / > 2000 chars **after stripping** | 422 | FastAPI validation error |
| Agent hit `max_turns` (`ask_fn` returns `None`) | 504 | `{"detail": "The agent did not finish within its turn limit."}` (existing message) |
| Provider failure (`UpstreamError`) | 502 | `{"detail": "Model provider error: <kind>"}`, where `<kind>` is one of the values below |
| Any other exception | 500 | `{"detail": "Internal error"}`, exactly this, nothing else |

Provider error kinds (mapping done in `default_ask`, from `openai` exceptions):

| Exception | kind |
|---|---|
| `openai.RateLimitError` | `rate limited` |
| `openai.AuthenticationError`, `openai.PermissionDeniedError` | `authentication failed` |
| `openai.APIConnectionError` (includes `APITimeoutError`) | `unreachable` |
| any other `openai.APIError` | `error` |

The 502 body contains only the kind: never the raw exception text, the URL, or a key.

**`GET /health`** → 200 `{"status": "ok", "version": API_VERSION}`. Never calls `ask_fn` or `build_agent()`.

**Python interfaces (`orbitra/agent/api.py`)**
- `API_VERSION = "1.1"` (bumped from "1.0": new error codes). One constant, used by both `FastAPI(version=...)` and `/health`.
- `class UpstreamError(Exception)` carries the `kind` (one of the four above).
- `async def default_ask(question: str)` → result object with `answer, tool_calls, model_calls, input_tokens, output_tokens`, or `None` on max_turns.
  It uses `build_agent()`, `ask()` and `extract_tool_calls()` from `step2_agents_sdk.py` and copies none of their logic. It raises `UpstreamError(kind) from exc` on `openai.APIError`.
- `def create_app(ask_fn=None) -> FastAPI`: `ask_fn` is an async callable `(str) -> result | None`, and it defaults to `default_ask`. Each call returns a new, independent app.
- `app = create_app()` at module level.

## 5. Constraints
- Everything goes through the agent: `ask()` in `orbitra.agent` / `POST /ask`.
- Dependencies: none added. Use FastAPI, pydantic, `openai` (already installed with `openai-agents`), the standard `logging`, and `httpx` (dev, for `TestClient`).
- Security: 422 is returned before any model call. 500 and 502 bodies never contain exception messages. A missing `.env` (`RuntimeError` from `build_agent()`) gives 500, not 502. The app must import and serve `/health` and `/docs` without a `.env`.
- Logging: on 500 and 502, `logger.exception(...)` logs the stack trace only, **never the question text** (it may contain sensitive incident details). It never logs headers or keys.
- Cost: zero model calls in tests. One manual real `POST /ask` at the end, approved by the developer.

## 6. Edge cases
- `"   "`, `"\n\t"` → 422. `"  ab  "` (2 chars after strip) → 422. `"abc"` → 200.
- A question of 2000 characters plus surrounding spaces → 200. 2001 characters after strip → 422.
- The question is passed to `ask_fn` **stripped**.
- Body `{}`, `{"question": null}`, `{"question": 42}`, non-JSON body → 422.
- Extra JSON fields are ignored (not forbidden).
- `ask_fn` raises `RuntimeError("secret-xyz")` → 500 `{"detail": "Internal error"}`, and `secret-xyz` does not appear in the response.
- A tool output longer than 500 characters is truncated to 500 in the response. A tool output of `None` becomes `""`.
- `GET /health` works even when `ask_fn` always raises.
- Two apps from `create_app(fake1)` and `create_app(fake2)` do not share their `ask_fn`.

## 7. Files likely touched
- `orbitra/agent/api.py`
- `tests/test_api.py` (new)

## 8. Acceptance criteria (how we VERIFY it is done)
Each line is a command or a precise observable behaviour.
- [ ] `pytest` passes, including new tests in `tests/test_api.py` for: 200, every 422 case of §6, 504, 502 (one test per kind), 500 without leak, `/health` (version present, `ask_fn` not called), stripped question forwarded, output truncation.
- [ ] The provider-error mapping is unit-tested by building `openai` exceptions offline (with `httpx.Request`/`httpx.Response`), with no network.
- [ ] `tests/test_api.py` never imports `default_ask` for a real run, and the conftest network guard stays active.
- [ ] `ruff check .` passes.
- [ ] `uvicorn orbitra.agent.api:app` starts. `curl -s http://127.0.0.1:8000/health` → `{"status":"ok","version":"<API_VERSION>"}`.
- [ ] `curl -s -X POST http://127.0.0.1:8000/ask -H "Content-Type: application/json" -d '{"question":"   "}'` → HTTP 422.
- [ ] One manual real call, approved by the developer: `POST /ask {"question": "What is the MTTR of the Payments API?"}` → 200 with an `incident_stats` tool call.
- [ ] `git diff` touches only the files in §7 (plus this spec).

## 9. Open questions
- None

## 10. Assumptions
- `ask()` returns `None` on `MaxTurnsExceeded`, and `build_agent()` raises `RuntimeError` when configuration is missing (read in `step2_agents_sdk.py` and `config.py`).
- The `AskRequest`, `ToolCall` and `AskResponse` models and `MAX_OUTPUT_CHARS = 500` are kept as they are.
- The exported `router` stays importable for `app.include_router(router)` (README). The routes read `ask_fn` from `request.app.state`, and fall back to `default_ask` when it is not set.
- Tests use `TestClient(app, raise_server_exceptions=False)` so that the 500 handler runs as it does in production.
- The agent is still built per request (not at import), as in session 4.
