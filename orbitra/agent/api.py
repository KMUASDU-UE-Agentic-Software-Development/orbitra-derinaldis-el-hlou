"""
api.py — The agent over HTTP (FastAPI). Spec: specs/production-api.md

    POST /ask   {"question": "..."}  ->  answer + tool calls + usage
    GET  /health                     ->  {"status": "ok", "version": API_VERSION}

Status codes of POST /ask:
    200 answer · 422 invalid question (no model call) · 504 agent hit max_turns
    502 model provider failure · 500 anything else (details in the server log only)

Run (from the project root):
    uvicorn orbitra.agent.api:app --reload
    then open http://127.0.0.1:8000/docs

Tests build their own app with a fake agent:
    app = create_app(ask_fn=my_fake)      # async (question: str) -> result | None

Already have a FastAPI app in your copilot? Do not start a second one:
    from orbitra.agent.api import router as agent_router
    app.include_router(agent_router)      # uses default_ask
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Annotated

import openai
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from .step2_agents_sdk import ask, build_agent, extract_tool_calls

API_VERSION = "1.1"  # 1.1: 422 on blank questions, 502 provider errors, generic 500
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


router = APIRouter()


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": API_VERSION}


@router.post("/ask", response_model=AskResponse)
async def ask_endpoint(body: AskRequest, request: Request) -> AskResponse:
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


async def _internal_error(request: Request, exc: Exception) -> JSONResponse:
    # Path only: never the body, headers or exception text in the response.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal error"})


def create_app(ask_fn=None) -> FastAPI:
    """Build a new, independent app. ask_fn: async (question: str) -> result | None, default default_ask."""
    app = FastAPI(title="Orbitra Ops Copilot — agent", version=API_VERSION)
    app.state.ask_fn = ask_fn or default_ask
    app.include_router(router)
    app.add_exception_handler(Exception, _internal_error)
    return app


app = create_app()
