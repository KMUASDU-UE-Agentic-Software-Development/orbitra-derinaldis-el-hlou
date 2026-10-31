"""
api.py — The agent over HTTP (FastAPI).

Session 4 (bonus): POST /ask works on a developer laptop.
Session 5 (module A): make it production-ready, WITH Claude Code. The TODO 5.x below are
the minimum the spec must cover; write the spec with /spec, then let Claude implement it.

    POST /ask   {"question": "..."}  ->  answer + tool calls + usage
    GET  /health

Run (from the project root):
    uvicorn orbitra.agent.api:app --reload
    then open http://127.0.0.1:8000/docs

Already have a FastAPI app in your copilot? Do not start a second one:
    from orbitra.agent.api import router as agent_router
    app.include_router(agent_router)
"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field

from .step2_agents_sdk import ask, build_agent, extract_tool_calls

MAX_OUTPUT_CHARS = 500  # keep responses compact: a client does not need whole documents

# ---------------------------------------------------------------------------
# Session 5 · Module A — production readiness. The minimum your spec must cover:
#
# TODO 5.1 Validation: a blank or whitespace-only question is a 422, like a too short or
#          too long one. Never let an invalid request reach the model (it costs tokens).
# TODO 5.2 Errors never leak: any unexpected exception returns
#          500 {"detail": "Internal error"}, the details go to the server log only.
# TODO 5.3 Provider errors (Azure/Groq down, 429, bad key) return 502 with a clear
#          message, distinct from 504 (the agent hit max_turns). Implement default_ask().
# TODO 5.4 App factory: create_app(ask_fn=None) so tests inject a fake agent and never
#          call a real model. The module-level `app` must come from create_app().
# TODO 5.5 GET /health returns the API version and never calls the model.
# TODO 5.6 Tests in tests/test_api.py with FastAPI's TestClient and a fake ask_fn:
#          200, every 422 case, 502, 504, 500 without leak, /health. No network.
# ---------------------------------------------------------------------------


class UpstreamError(Exception):
    """The model provider failed (network error, 5xx, 429, authentication)."""


async def default_ask(question: str):
    """Run the real agent on one question (used outside tests).

    Must return an object with answer, tool_calls, model_calls, input_tokens and
    output_tokens, or None when the max_turns guardrail fired, and raise UpstreamError
    when the provider fails.
    """
    raise NotImplementedError("TODO 5.3: run the agent and translate provider errors into UpstreamError")


def create_app(ask_fn=None) -> FastAPI:
    """Build the FastAPI application. ask_fn defaults to default_ask."""
    raise NotImplementedError("TODO 5.4: app factory with an injectable ask_fn")


# --------------------------- session-4 version below ---------------------------


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000, examples=["What is the MTTR of the Payments API?"])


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


def get_agent():
    """Build the agent per request, not at import: the app must start even if .env
    is not filled in yet, so /health and /docs still work. Building is cheap (no
    network call); the model is only called inside the run."""
    return build_agent()


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.post("/ask", response_model=AskResponse)
async def ask_endpoint(request: AskRequest) -> AskResponse:
    result = await ask(get_agent(), request.question)
    if result is None:
        # The max_turns guardrail fired: say so explicitly, never return a half answer.
        raise HTTPException(status_code=504, detail="The agent did not finish within its turn limit.")
    usage = result.context_wrapper.usage
    calls = [
        ToolCall(tool=c["tool"], arguments=c["arguments"], output=(c["output"] or "")[:MAX_OUTPUT_CHARS])
        for c in extract_tool_calls(result)
    ]
    return AskResponse(
        answer=str(result.final_output),
        tool_calls=calls,
        model_calls=usage.requests,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )


app = FastAPI(title="Orbitra Ops Copilot — agent", version="1.0")  # TODO 5.4: app = create_app()
app.include_router(router)
