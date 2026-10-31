"""
api.py — BONUS: expose the agent to the Ops Copilot over HTTP (FastAPI).   [SOLUTION]

    POST /ask   {"question": "..."}  ->  answer + tool calls + usage
    GET  /health

Run (from the project root):
    uvicorn orbitra.agent.api:app --reload
    then open http://127.0.0.1:8000/docs and try POST /ask

Already have a FastAPI app in your copilot? Do not start a second one:
    from orbitra.agent.api import router as agent_router
    app.include_router(agent_router)

NB: no authentication here. Fine on your laptop; never like this in production
(every call costs tokens and reads internal documents).
"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field

from .step2_agents_sdk import ask, build_agent, extract_tool_calls

MAX_OUTPUT_CHARS = 500  # keep responses compact: a client does not need whole documents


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
    return AskResponse(answer=str(result.final_output), tool_calls=calls, model_calls=usage.requests,
                       input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)


app = FastAPI(title="Orbitra Ops Copilot — agent", version="1.0")
app.include_router(router)
