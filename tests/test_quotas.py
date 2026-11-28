"""Offline tests for per-user API keys and quotas (spec: specs/per-user-quotas-api-keys.md).

Keys are generated per test run (secrets.token_urlsafe), never hard-coded. Auth is never disabled:
every test configures keys through QuotaSettings and sends X-API-Key. No real model call.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass, field

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orbitra.agent import api
from orbitra.agent.api import UpstreamError, create_app
from orbitra.agent.quotas import QuotaSettings, parse_api_keys

AUTH_BODY = {"detail": "Invalid or missing API key."}
ENV_VARS = (
    "ORBITRA_API_KEYS",
    "ORBITRA_RATE_LIMIT_PER_MIN",
    "ORBITRA_TOKEN_BUDGET_PER_DAY",
    "PRICE_CHAT_IN_PER_1M",
    "PRICE_CHAT_OUT_PER_1M",
)


@dataclass
class FakeResult:
    answer: str = "answer"
    tool_calls: list[dict] = field(default_factory=list)
    model_calls: int = 1
    input_tokens: int = 100
    output_tokens: int = 20


class FakeAsk:
    def __init__(self, result=None, exc: Exception | None = None, *, returns_none: bool = False):
        self.result = None if returns_none else (result or FakeResult())
        self.exc = exc
        self.calls: list[str] = []

    async def __call__(self, question: str):
        self.calls.append(question)
        if self.exc is not None:
            raise self.exc
        return self.result


def new_key() -> str:
    return secrets.token_urlsafe(32)


@pytest.fixture
def keys() -> dict[str, str]:
    return {"alice": new_key(), "bob": new_key()}


def make_settings(keys: dict[str, str], **overrides) -> QuotaSettings:
    values = {"rate_limit_per_min": 10, "token_budget_per_day": 50_000, "price_in": 0.0, "price_out": 0.0}
    values.update(overrides)
    return QuotaSettings(api_keys=dict(keys), **values)


def client(fake, settings: QuotaSettings, **app_kwargs) -> TestClient:
    return TestClient(create_app(fake, settings=settings, **app_kwargs), raise_server_exceptions=False)


@pytest.fixture
def clean_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


# ------------------------------------------------------------------ parse_api_keys


def test_parse_api_keys_valid_strips_items_and_splits_on_first_colon():
    k1, k2 = new_key(), "a:b:" + "x" * 40
    parsed = parse_api_keys(f"  alice:{k1} ,\tbob_2-x:{k2}  ")
    assert parsed == {"alice": k1, "bob_2-x": k2}


SECRET = "s3cr3t-" + "k" * 40  # obviously fake, lives only in tests/


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "   ",
        ",,",
        SECRET,  # no ':' at all (a bare key pasted by mistake)
        f":{SECRET}",  # empty user
        "alice:",  # empty key
        "alice:" + SECRET[:31],  # 31 chars
        f"alice:{SECRET[:20]} {SECRET[20:]}",  # whitespace inside the key
        f"al ice:{SECRET}",  # invalid user id
        f"al@ice:{SECRET}",
        f"{'u' * 65}:{SECRET}",  # user id too long
        f"alice:{SECRET},alice:{SECRET}x",  # duplicate user
        f"alice:{SECRET},bob:{SECRET}",  # duplicate key
    ],
    ids=[
        "unset", "empty", "blank", "only-commas", "no-colon", "empty-user", "empty-key", "short-key",
        "key-with-space", "user-with-space", "user-bad-char", "user-too-long", "dup-user", "dup-key",
    ],
)
def test_parse_api_keys_invalid(raw):
    with pytest.raises(ValueError) as info:
        parse_api_keys(raw)
    message = str(info.value)
    assert "ORBITRA_API_KEYS" in message
    for fragment in (SECRET, SECRET[:20], SECRET[20:], SECRET[:31]):
        assert fragment not in message


def test_short_key_message_names_the_user_not_the_key():
    with pytest.raises(ValueError, match="'bob'.*shorter than 32") as info:
        parse_api_keys("bob:" + SECRET[:10])
    assert SECRET[:10] not in str(info.value)


# ------------------------------------------------------------------ QuotaSettings.from_env


def test_from_env_defaults(clean_env, keys):
    clean_env.setenv("ORBITRA_API_KEYS", ",".join(f"{u}:{k}" for u, k in keys.items()))
    s = QuotaSettings.from_env()
    assert s.api_keys == keys
    assert (s.rate_limit_per_min, s.token_budget_per_day, s.price_in, s.price_out) == (10, 50_000, 0.0, 0.0)


def test_from_env_reads_values(clean_env, keys):
    clean_env.setenv("ORBITRA_API_KEYS", f"alice:{keys['alice']}")
    clean_env.setenv("ORBITRA_RATE_LIMIT_PER_MIN", "3")
    clean_env.setenv("ORBITRA_TOKEN_BUDGET_PER_DAY", "1000")
    clean_env.setenv("PRICE_CHAT_IN_PER_1M", "2.5")
    clean_env.setenv("PRICE_CHAT_OUT_PER_1M", "10")
    s = QuotaSettings.from_env()
    assert (s.rate_limit_per_min, s.token_budget_per_day, s.price_in, s.price_out) == (3, 1000, 2.5, 10.0)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ORBITRA_RATE_LIMIT_PER_MIN", "0"),
        ("ORBITRA_RATE_LIMIT_PER_MIN", "-1"),
        ("ORBITRA_RATE_LIMIT_PER_MIN", "abc"),
        ("ORBITRA_RATE_LIMIT_PER_MIN", "1.5"),
        ("ORBITRA_TOKEN_BUDGET_PER_DAY", "0"),
        ("ORBITRA_TOKEN_BUDGET_PER_DAY", "-1"),
        ("ORBITRA_TOKEN_BUDGET_PER_DAY", "abc"),
        ("PRICE_CHAT_IN_PER_1M", "-1"),
        ("PRICE_CHAT_IN_PER_1M", "abc"),
        ("PRICE_CHAT_OUT_PER_1M", "nan"),
        ("PRICE_CHAT_OUT_PER_1M", "inf"),
    ],
)
def test_from_env_invalid_values(clean_env, keys, name, value):
    clean_env.setenv("ORBITRA_API_KEYS", f"alice:{keys['alice']}")
    clean_env.setenv(name, value)
    with pytest.raises(ValueError, match=name) as info:
        QuotaSettings.from_env()
    assert keys["alice"] not in str(info.value)


def test_from_env_missing_keys(clean_env):
    with pytest.raises(ValueError, match="ORBITRA_API_KEYS"):
        QuotaSettings.from_env()


def test_repr_hides_keys(keys):
    s = make_settings(keys)
    assert keys["alice"] not in repr(s)
    assert keys["bob"] not in repr(s)


# ------------------------------------------------------------------ 401


def _bad_headers(keys):
    alice = keys["alice"]
    other_wrong = "Z" * len(keys["bob"])
    return [
        ({}, "missing"),
        ({"X-API-Key": ""}, "empty"),
        ({"X-API-Key": new_key()}, "wrong"),
        ({"X-API-Key": alice + " "}, "trailing-space"),
        ({"X-API-Key": " " + alice}, "leading-space"),
        ({"X-API-Key": other_wrong}, "same-length-as-bob"),
        ({"X-API-Key": "clé-ünïcødé".encode()}, "non-ascii-utf8"),
        ({"X-API-Key": b"\xe9\xff" * 20}, "non-ascii-latin1"),
    ]


def test_every_bad_key_gets_the_same_401(keys):
    fake = FakeAsk()
    c = client(fake, make_settings(keys))
    for headers, case in _bad_headers(keys):
        r = c.post("/ask", json={"question": "abc"}, headers=headers)
        assert r.status_code == 401, case
        assert r.json() == AUTH_BODY, case
        assert r.headers["WWW-Authenticate"] == "ApiKey", case
    assert fake.calls == []


def test_401_comes_before_body_validation(keys):
    fake = FakeAsk()
    r = client(fake, make_settings(keys)).post("/ask", json={"question": "  "})
    assert r.status_code == 401
    assert fake.calls == []


@pytest.mark.parametrize("user", ["alice", "bob"])
def test_right_key_200(keys, user):
    fake = FakeAsk()
    r = client(fake, make_settings(keys)).post("/ask", json={"question": "abc"}, headers={"X-API-Key": keys[user]})
    assert r.status_code == 200
    assert fake.calls == ["abc"]


def test_health_needs_no_key(keys):
    r = client(FakeAsk(), make_settings(keys)).get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "1.2"}


def test_missing_config_with_valid_key_is_500(keys, monkeypatch):
    def no_config():
        raise RuntimeError("LLM_API_KEY missing in .env")

    monkeypatch.setattr(api, "build_agent", no_config)
    c = TestClient(create_app(settings=make_settings(keys)), raise_server_exceptions=False)
    r = c.post("/ask", json={"question": "abc"}, headers={"X-API-Key": keys["alice"]})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal error"}


# ------------------------------------------------------------------ startup refusal, fail closed


def test_startup_refused_without_keys(clean_env):
    fake = FakeAsk()
    with pytest.raises(ValueError, match="ORBITRA_API_KEYS"):
        with TestClient(create_app(fake)):
            pass
    assert fake.calls == []


def test_startup_loads_keys_from_env(clean_env, keys):
    clean_env.setenv("ORBITRA_API_KEYS", f"alice:{keys['alice']}")
    fake = FakeAsk()
    with TestClient(create_app(fake)) as c:
        assert c.post("/ask", json={"question": "abc"}, headers={"X-API-Key": keys["alice"]}).status_code == 200
        assert c.post("/ask", json={"question": "abc"}).status_code == 401
    assert fake.calls == ["abc"]


def test_bare_router_fails_closed(keys):
    fake = FakeAsk()
    app = FastAPI()
    app.state.ask_fn = fake
    app.include_router(api.router)
    c = TestClient(app, raise_server_exceptions=False)
    r = c.post("/ask", json={"question": "abc"}, headers={"X-API-Key": keys["alice"]})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal error"}
    assert c.get("/health").status_code == 200
    assert fake.calls == []


# ------------------------------------------------------------------ keys never logged


@pytest.mark.parametrize(
    ("fake", "header", "status"),
    [
        (FakeAsk(), "wrong", 401),
        (FakeAsk(exc=UpstreamError("error")), "alice", 502),
        (FakeAsk(exc=RuntimeError("boom")), "alice", 500),
    ],
    ids=["401", "502", "500"],
)
def test_keys_never_logged(keys, caplog, fake, header, status):
    sent = keys["alice"] if header == "alice" else keys["alice"][:-1] + "!"
    with caplog.at_level(logging.DEBUG):
        r = client(fake, make_settings(keys)).post("/ask", json={"question": "abc"}, headers={"X-API-Key": sent})
    assert r.status_code == status
    for key in (*keys.values(), sent):
        assert key not in caplog.text
        assert key not in r.text
