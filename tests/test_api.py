"""Offline tests for the HTTP API (spec: specs/production-api.md).

Every test injects a fake ask_fn through create_app(ask_fn=...), or monkeypatches the agent
entry points used by default_ask. No real model call, no network (see conftest.no_network).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
from dataclasses import dataclass, field
from types import SimpleNamespace

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from orbitra.agent import api
from orbitra.agent.api import API_VERSION, UpstreamError, create_app, default_ask
from orbitra.agent.quotas import QuotaSettings

TURN_LIMIT_MSG = "The agent did not finish within its turn limit."


@dataclass
class FakeResult:
    answer: str = "The MTTR of payments is 42 minutes. Sources: incident_stats"
    tool_calls: list[dict] = field(default_factory=lambda: [
        {"tool": "incident_stats", "arguments": '{"service": "payments"}', "output": "payments: 42 min"},
    ])
    model_calls: int = 2
    input_tokens: int = 100
    output_tokens: int = 20


class FakeAsk:
    """Async fake ask_fn: records the questions it receives, then returns or raises."""

    def __init__(self, result=None, exc: Exception | None = None, *, returns_none: bool = False):
        self.result = None if returns_none else (result or FakeResult())
        self.exc = exc
        self.calls: list[str] = []

    async def __call__(self, question: str):
        self.calls.append(question)
        if self.exc is not None:
            raise self.exc
        return self.result


def client_for(fake) -> TestClient:
    # Auth is never disabled: a generated test key with high limits, sent on every request.
    key = secrets.token_urlsafe(32)
    settings = QuotaSettings(
        api_keys={"tester": hashlib.sha256(key.encode("utf-8")).hexdigest()}, rate_limit_per_min=10_000, token_budget_per_day=10**12, price_in=0, price_out=0
    )
    return TestClient(create_app(fake, settings=settings), headers={"X-API-Key": key}, raise_server_exceptions=False)


# ------------------------------------------------------------------ 200 / success


def test_ask_success_200():
    fake = FakeAsk()
    r = client_for(fake).post("/ask", json={"question": "What is the MTTR of the Payments API?"})
    assert r.status_code == 200
    assert r.json() == {
        "answer": "The MTTR of payments is 42 minutes. Sources: incident_stats",
        "tool_calls": [{"tool": "incident_stats", "arguments": '{"service": "payments"}', "output": "payments: 42 min"}],
        "model_calls": 2,
        "input_tokens": 100,
        "output_tokens": 20,
    }
    assert fake.calls == ["What is the MTTR of the Payments API?"]


def test_question_is_stripped_before_ask_fn():
    fake = FakeAsk()
    r = client_for(fake).post("/ask", json={"question": "  \n What is MTTR?\t "})
    assert r.status_code == 200
    assert fake.calls == ["What is MTTR?"]


@pytest.mark.parametrize("question", ["abc", " " + "x" * 2000 + " "], ids=["min-3", "max-2000-padded"])
def test_boundaries_200(question):
    fake = FakeAsk()
    r = client_for(fake).post("/ask", json={"question": question})
    assert r.status_code == 200
    assert fake.calls == [question.strip()]


def test_extra_fields_are_ignored():
    fake = FakeAsk()
    r = client_for(fake).post("/ask", json={"question": "abc", "foo": 1})
    assert r.status_code == 200
    assert fake.calls == ["abc"]


def test_tool_output_truncated_and_none_becomes_empty():
    result = FakeResult(tool_calls=[
        {"tool": "read_file", "arguments": "{}", "output": "y" * 600},
        {"tool": "list_documents", "arguments": "{}", "output": None},
    ])
    r = client_for(FakeAsk(result)).post("/ask", json={"question": "abc"})
    assert r.status_code == 200
    outputs = [c["output"] for c in r.json()["tool_calls"]]
    assert outputs == ["y" * api.MAX_OUTPUT_CHARS, ""]
    assert api.MAX_OUTPUT_CHARS == 500


# ------------------------------------------------------------------ 422 / validation


@pytest.mark.parametrize(
    "body",
    [
        {"question": "   "},
        {"question": "\n\t"},
        {"question": "  ab  "},
        {"question": "x" * 2001},
        {},
        {"question": None},
        {"question": 42},
    ],
    ids=["spaces", "newline-tab", "2-chars-after-strip", "2001-chars", "empty-body", "null", "int"],
)
def test_invalid_question_422_without_model_call(body):
    fake = FakeAsk()
    r = client_for(fake).post("/ask", json=body)
    assert r.status_code == 422
    assert fake.calls == []


def test_non_json_body_422():
    fake = FakeAsk()
    r = client_for(fake).post("/ask", content=b"not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert fake.calls == []


# ------------------------------------------------------------------ 504 / 502 / 500


def test_max_turns_504():
    r = client_for(FakeAsk(returns_none=True)).post("/ask", json={"question": "abc"})
    assert r.status_code == 504
    assert r.json() == {"detail": TURN_LIMIT_MSG}


@pytest.mark.parametrize("kind", ["rate limited", "authentication failed", "unreachable", "error"])
def test_upstream_error_502(kind):
    r = client_for(FakeAsk(exc=UpstreamError(kind))).post("/ask", json={"question": "abc"})
    assert r.status_code == 502
    assert r.json() == {"detail": f"Model provider error: {kind}"}


def test_unexpected_error_500_does_not_leak():
    r = client_for(FakeAsk(exc=RuntimeError("secret-xyz"))).post("/ask", json={"question": "abc"})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal error"}
    assert "secret-xyz" not in r.text


@pytest.mark.parametrize("exc", [RuntimeError("boom"), UpstreamError("error")], ids=["500", "502"])
def test_errors_are_logged_without_the_question(exc, caplog):
    question = "confidential incident on host db-prod-7"
    with caplog.at_level(logging.ERROR):
        client_for(FakeAsk(exc=exc)).post("/ask", json={"question": question})
    records = [rec for rec in caplog.records if rec.name == api.logger.name]
    assert records, "the error must be logged server-side"
    assert any(rec.exc_info for rec in records), "the stack trace must be logged"
    assert question not in caplog.text


def test_missing_env_is_500_not_502(monkeypatch):
    def no_config():
        raise RuntimeError("LLM_API_KEY missing in .env")

    monkeypatch.setattr(api, "build_agent", no_config)
    r = TestClient(create_app(), raise_server_exceptions=False).post("/ask", json={"question": "abc"})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal error"}


# ------------------------------------------------------------------ /health, factory


def test_health_returns_version_without_calling_ask_fn():
    fake = FakeAsk(exc=RuntimeError("must not be called"))
    r = client_for(fake).get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": API_VERSION}
    assert API_VERSION == "1.2"
    assert fake.calls == []


def test_health_does_not_build_the_agent(monkeypatch):
    def boom():
        raise AssertionError("build_agent must not be called by /health")

    monkeypatch.setattr(api, "build_agent", boom)
    r = TestClient(create_app(), raise_server_exceptions=False).get("/health")
    assert r.status_code == 200


def test_apps_are_independent():
    f1, f2 = FakeAsk(FakeResult(answer="one")), FakeAsk(FakeResult(answer="two"))
    c1, c2 = client_for(f1), client_for(f2)
    assert c1.post("/ask", json={"question": "abc"}).json()["answer"] == "one"
    assert c2.post("/ask", json={"question": "def"}).json()["answer"] == "two"
    assert f1.calls == ["abc"]
    assert f2.calls == ["def"]


def test_module_app_and_router():
    assert api.app.version == API_VERSION
    paths = {route.path for route in api.router.routes}
    assert {"/ask", "/health"} <= paths


# ------------------------------------------------------------------ default_ask (offline)

_REQUEST = httpx.Request("POST", "http://provider.invalid/v1/chat/completions")


def _status_error(cls, status: int):
    return cls("raw provider message with sk-secret", response=httpx.Response(status, request=_REQUEST), body=None)


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (_status_error(openai.RateLimitError, 429), "rate limited"),
        (_status_error(openai.AuthenticationError, 401), "authentication failed"),
        (_status_error(openai.PermissionDeniedError, 403), "authentication failed"),
        (openai.APIConnectionError(request=_REQUEST), "unreachable"),
        (openai.APITimeoutError(request=_REQUEST), "unreachable"),
        (_status_error(openai.InternalServerError, 500), "error"),
        (openai.APIError("raw provider message with sk-secret", request=_REQUEST, body=None), "error"),
    ],
    ids=["429", "401", "403", "connection", "timeout", "500", "generic"],
)
def test_default_ask_maps_provider_errors(monkeypatch, exc, kind):
    async def failing_ask(agent, question):
        raise exc

    monkeypatch.setattr(api, "build_agent", lambda: object())
    monkeypatch.setattr(api, "ask", failing_ask)
    with pytest.raises(UpstreamError) as info:
        asyncio.run(default_ask("abc"))
    assert info.value.kind == kind
    assert info.value.__cause__ is exc
    assert str(info.value) == kind
    assert "sk-secret" not in str(info.value)


def test_default_ask_maps_result(monkeypatch):
    run_result = SimpleNamespace(
        final_output="final answer",
        new_items=[],
        context_wrapper=SimpleNamespace(usage=SimpleNamespace(requests=3, input_tokens=11, output_tokens=7)),
    )
    seen = []

    async def fake_ask(agent, question):
        seen.append(question)
        return run_result

    monkeypatch.setattr(api, "build_agent", lambda: object())
    monkeypatch.setattr(api, "ask", fake_ask)
    monkeypatch.setattr(api, "extract_tool_calls", lambda r: [{"tool": "t", "arguments": "{}", "output": "o"}])
    result = asyncio.run(default_ask("abc"))
    assert seen == ["abc"]
    assert (result.answer, result.model_calls, result.input_tokens, result.output_tokens) == ("final answer", 3, 11, 7)
    assert result.tool_calls == [{"tool": "t", "arguments": "{}", "output": "o"}]


def test_default_ask_returns_none_on_max_turns(monkeypatch):
    async def max_turns(agent, question):
        return None

    monkeypatch.setattr(api, "build_agent", lambda: object())
    monkeypatch.setattr(api, "ask", max_turns)
    assert asyncio.run(default_ask("abc")) is None
