"""
api.py — The agent over HTTP (FastAPI).
Specs: specs/production-api.md, specs/per-user-quotas-api-keys.md

    POST /ask   {"question": "..."}  + X-API-Key  ->  answer + tool calls + usage
    GET  /my-usage                   + X-API-Key  ->  the caller's requests, tokens, budget and cost today (UTC)
    GET  /health                     (public)     ->  {"status": "ok", "version": API_VERSION}

Every caller has their own key, sent in X-API-Key. ORBITRA_API_KEYS stores only its SHA-256 hash
(user1:<sha256 hex of key1>,user2:...): the server hashes the incoming key and compares the digests.
The app refuses to start when the keys or quota settings are missing or invalid (see quotas.py).

Status codes of POST /ask:
    200 answer · 401 invalid or missing API key
    429 rate limit exceeded or token budget exhausted (Retry-After, no model call)
    422 invalid question (no model call)
    504 agent hit max_turns · 502 model provider failure · 500 anything else (details in the server log only)

Run (from the project root, with ORBITRA_API_KEYS set in the environment):
    uvicorn orbitra.agent.api:app --reload
    then open http://127.0.0.1:8000/docs

Tests build their own app with a fake agent and explicit settings:
    app = create_app(ask_fn=my_fake, settings=QuotaSettings(api_keys={user: sha256_hex}))

Already have a FastAPI app in your copilot? Do not start a second one:
    from orbitra.agent.api import router as agent_router
    app.include_router(agent_router)      # needs app.state.settings, else /ask fails closed with 500
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated

import openai
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field, StringConstraints

from ..search.cost import QuestionUsage, cost_usd
from .quotas import Clock, InMemoryUsageStore, QuotaSettings, UsageStore, seconds_to_utc_midnight, utc_day
from .step2_agents_sdk import ask, build_agent, extract_tool_calls

API_VERSION = "1.2"  # 1.1: 422 on blank questions, 502 provider errors, generic 500 · 1.2: per-user keys, quotas
MAX_OUTPUT_CHARS = 500  # keep responses compact: a client does not need whole documents

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Agent call: the only place that touches the real agent
# ---------------------------------------------------------------------------


class UpstreamError(Exception):
    """The model provider failed. `kind` is safe to show to clients (no raw provider text)."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def _provider_error_kind(exc: openai.APIError) -> str:
    if isinstance(exc, openai.RateLimitError):
        return "rate limited"
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "authentication failed"
    if isinstance(exc, openai.APIConnectionError):  # includes APITimeoutError
        return "unreachable"
    return "error"


@dataclass
class AskResult:
    answer: str
    tool_calls: list[dict]
    model_calls: int
    input_tokens: int
    output_tokens: int


async def default_ask(question: str) -> AskResult | None:
    """Run the real agent on one question. None when max_turns fired; UpstreamError on provider failure.

    The agent is built per request, not at import, so the app starts (and /health, /docs work)
    even without a .env. A missing configuration raises RuntimeError -> 500, not 502.
    """
    agent = build_agent()
    try:
        result = await ask(agent, question)
    except openai.APIError as exc:
        raise UpstreamError(_provider_error_kind(exc)) from exc
    if result is None:
        return None
    usage = result.context_wrapper.usage
    return AskResult(
        answer=str(result.final_output),
        tool_calls=extract_tool_calls(result),
        model_calls=usage.requests,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )


# ---------------------------------------------------------------------------
# HTTP models and routes
# ---------------------------------------------------------------------------


class AskRequest(BaseModel):
    # Stripped BEFORE the length checks: "   " or "  ab  " is a 422 and never reaches the model.
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)] = Field(
        examples=["What is the MTTR of the Payments API?"]
    )


class ToolCall(BaseModel):
    tool: str | None
    arguments: str | None
    output: str | None


class AskResponse(BaseModel):
    answer: str
    tool_calls: list[ToolCall]
    model_calls: int
    input_tokens: int
    output_tokens: int


class UsageResponse(BaseModel):
    user: str
    day: str
    requests: int
    input_tokens: int
    output_tokens: int
    tokens_used: int
    token_budget: int
    remaining_tokens: int
    cost_usd: float


# ---------------------------------------------------------------------------
# Auth and quotas (run in a dependency: BEFORE the body is validated)
# ---------------------------------------------------------------------------

AUTH_ERROR = "Invalid or missing API key."
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Your personal Orbitra API key.")


def _settings(request: Request) -> QuotaSettings:
    """Fail closed: without settings (router used outside create_app) nothing is served."""
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, QuotaSettings):
        logger.error("No quota settings on the app (built without create_app?): refusing %s", request.url.path)
        raise HTTPException(status_code=500, detail="Internal error")
    return settings


def _match_user(settings: QuotaSettings, presented: str) -> str | None:
    """Hash the presented key, then compare in constant time against EVERY stored hash (no early exit)."""
    # utf-8 bytes: a non-ASCII header value hashes fine and simply matches nothing (401, not 500)
    candidate = hashlib.sha256(presented.encode("utf-8")).hexdigest().encode("ascii")
    matched = None
    for user, stored in settings.api_keys.items():
        if hmac.compare_digest(candidate, stored.encode("ascii")):
            matched = user
    return matched


async def authenticated_user(request: Request, api_key: Annotated[str | None, Security(_api_key_header)]) -> str:
    """The caller's user id, or 401. The header is never logged and never echoed."""
    settings = _settings(request)
    user = _match_user(settings, api_key or "")
    if user is None:
        logger.info("Rejected %s %s: invalid or missing API key", request.method, request.url.path)
        raise HTTPException(status_code=401, detail=AUTH_ERROR, headers={"WWW-Authenticate": "ApiKey"})
    return user


async def ask_guard(request: Request, user: Annotated[str, Depends(authenticated_user)]) -> str:
    """Everything POST /ask checks before the body is validated: auth (401), rate limit (429),
    token budget (429), then count the request.

    No await between the checks and the count, so they are atomic on the event loop. A 429 is not
    counted and does not use the window (spec §6); a request that passes is counted even if it then
    ends in 422/502/504/500.
    """
    settings: QuotaSettings = request.app.state.settings
    store: UsageStore = request.app.state.store
    now = request.app.state.clock()
    retry_after = store.rate_retry_after(user, now, settings.rate_limit_per_min)
    if retry_after is not None:
        logger.info("Rate limit exceeded for user %s", user)
        raise HTTPException(status_code=429, detail="Rate limit exceeded.", headers={"Retry-After": str(retry_after)})
    if store.day_usage(user, now).tokens_used >= settings.token_budget_per_day:
        logger.info("Token budget exhausted for user %s", user)
        raise HTTPException(
            status_code=429,
            detail="Token budget exhausted.",
            headers={"Retry-After": str(seconds_to_utc_midnight(now))},
        )
    store.count_request(user, now)
    return user


router = APIRouter()


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": API_VERSION}


@router.post("/ask", response_model=AskResponse)
async def ask_endpoint(body: AskRequest, request: Request, user: Annotated[str, Depends(ask_guard)]) -> AskResponse:
    ask_fn = getattr(request.app.state, "ask_fn", default_ask)
    try:
        result = await ask_fn(body.question)
    except UpstreamError as exc:
        # Never log the question (it may hold sensitive incident details), only the stack trace.
        logger.exception("Model provider error (%s)", exc.kind)
        raise HTTPException(status_code=502, detail=f"Model provider error: {exc.kind}") from None
    if result is None:
        # The max_turns guardrail fired: say so explicitly, never return a half answer.
        raise HTTPException(status_code=504, detail="The agent did not finish within its turn limit.")
    # Only a finished run has usage; 502/504 record 0 tokens (known limit, spec §9).
    request.app.state.store.add_tokens(user, request.app.state.clock(), result.input_tokens, result.output_tokens)
    calls = [
        ToolCall(tool=c["tool"], arguments=c["arguments"], output=(c["output"] or "")[:MAX_OUTPUT_CHARS])
        for c in result.tool_calls
    ]
    return AskResponse(
        answer=result.answer,
        tool_calls=calls,
        model_calls=result.model_calls,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )


@router.get("/my-usage", response_model=UsageResponse)
async def my_usage(request: Request, user: Annotated[str, Depends(authenticated_user)]) -> UsageResponse:
    """The caller's own usage today (UTC). Never counted and never rate-limited."""
    settings: QuotaSettings = request.app.state.settings
    now = request.app.state.clock()
    day = request.app.state.store.day_usage(user, now)
    return UsageResponse(
        user=user,
        day=utc_day(now),
        requests=day.requests,
        input_tokens=day.input_tokens,
        output_tokens=day.output_tokens,
        tokens_used=day.tokens_used,
        token_budget=settings.token_budget_per_day,
        remaining_tokens=max(0, settings.token_budget_per_day - day.tokens_used),
        cost_usd=cost_usd(
            QuestionUsage(input_tokens=day.input_tokens, output_tokens=day.output_tokens),
            settings.price_in,
            settings.price_out,
            0,
        ),
    )


async def _internal_error(request: Request, exc: Exception) -> JSONResponse:
    # Path only: never the body, headers or exception text in the response.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal error"})


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Startup refusal: a ValueError here makes uvicorn exit with a non-zero code before serving.
    if app.state.settings is None:
        app.state.settings = QuotaSettings.from_env()
    yield


def create_app(
    ask_fn=None,
    *,
    settings: QuotaSettings | None = None,
    store: UsageStore | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Build a new, independent app (its own counters).

    ask_fn: async (question: str) -> result | None, default default_ask.
    settings: None -> QuotaSettings.from_env() at startup (lifespan); importing this module needs no env.
    store / clock: injectable so tests move time without sleeping. Defaults: InMemoryUsageStore, time.time.
    """
    app = FastAPI(title="Orbitra Ops Copilot — agent", version=API_VERSION, lifespan=_lifespan)
    app.state.ask_fn = ask_fn or default_ask
    app.state.settings = settings
    app.state.store = store if store is not None else InMemoryUsageStore()
    app.state.clock = clock or time.time
    app.include_router(router)
    app.add_exception_handler(Exception, _internal_error)
    return app


app = create_app()
