"""Offline tests for per-user API keys and quotas (spec: specs/per-user-quotas-api-keys.md).

Keys are generated per test run (secrets.token_urlsafe), never hard-coded. The config only ever holds
their SHA-256 hashes (key_hash). Auth is never disabled: every test configures hashes through QuotaSettings
and sends the key in X-API-Key. No real model call.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orbitra.agent import api
from orbitra.agent.api import UpstreamError, create_app
from orbitra.agent.quotas import InMemoryUsageStore, QuotaSettings, parse_api_keys
from orbitra.search.cost import QuestionUsage, cost_usd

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


def key_hash(key: str) -> str:
    """What ORBITRA_API_KEYS stores for a key: the sha256 hex digest of its UTF-8 bytes."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def hashes_of(keys: dict[str, str]) -> dict[str, str]:
    return {user: key_hash(key) for user, key in keys.items()}


def env_value(keys: dict[str, str]) -> str:
    return ",".join(f"{user}:{digest}" for user, digest in hashes_of(keys).items())


@pytest.fixture
def keys() -> dict[str, str]:
    return {"alice": new_key(), "bob": new_key()}


def make_settings(keys: dict[str, str], **overrides) -> QuotaSettings:
    values = {"rate_limit_per_min": 10, "token_budget_per_day": 50_000, "price_in": 0.0, "price_out": 0.0}
    values.update(overrides)
    return QuotaSettings(api_keys=hashes_of(keys), **values)


def client(fake, settings: QuotaSettings, **app_kwargs) -> TestClient:
    return TestClient(create_app(fake, settings=settings, **app_kwargs), raise_server_exceptions=False)


@pytest.fixture
def clean_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


# ------------------------------------------------------------------ parse_api_keys


def test_parse_api_keys_valid_strips_items():
    h1, h2 = key_hash(new_key()), key_hash(new_key())
    parsed = parse_api_keys(f"  alice:{h1} ,\tbob_2-x:{h2}  ")
    assert parsed == {"alice": h1, "bob_2-x": h2}


HASH = key_hash("obviously-fake-test-key")  # lives only in tests/


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "   ",
        ",,",
        HASH,  # no ':' at all (a bare hash pasted by mistake)
        f":{HASH}",  # empty user
        "alice:",  # empty value
        "alice:" + HASH[:63],  # 63 chars
        "alice:" + HASH + "0",  # 65 chars
        "alice:" + HASH.upper(),  # uppercase hex
        "alice:" + HASH[:63] + "g",  # non-hex character
        f"alice:{HASH[:20]} {HASH[21:]}",  # whitespace inside
        f"alice:{HASH[:20]}:{HASH[21:]}",  # ':' inside the value
        f"al ice:{HASH}",  # invalid user id
        f"al@ice:{HASH}",
        f"{'u' * 65}:{HASH}",  # user id too long
        f"alice:{HASH},alice:{key_hash('other')}",  # duplicate user
        f"alice:{HASH},bob:{HASH}",  # duplicate hash (same key twice)
        f"{HASH}:alice",  # swapped order: the hash is in the user position and matches the user-id pattern
        f"alice:{HASH[:63]}é",  # non-ASCII
    ],
    ids=[
        "unset", "empty", "blank", "only-commas", "no-colon", "empty-user", "empty-value", "63-chars",
        "65-chars", "uppercase-hex", "non-hex", "value-with-space", "value-with-colon", "user-with-space",
        "user-bad-char", "user-too-long", "dup-user", "dup-hash", "swapped-hash-user", "non-ascii",
    ],
)
def test_parse_api_keys_invalid(raw):
    with pytest.raises(ValueError) as info:
        parse_api_keys(raw)
    message = str(info.value)
    assert "ORBITRA_API_KEYS" in message
    for fragment in (HASH, HASH[:20], HASH[21:], HASH[:63], HASH.upper()):
        assert fragment not in message
    assert "alice" not in message  # the user part of an entry is never echoed either


def test_plaintext_key_in_config_is_rejected():
    key = new_key()
    with pytest.raises(ValueError, match=r"entry #1: not a SHA-256 hex digest") as info:
        parse_api_keys(f"alice:{key}")
    assert key not in str(info.value)
    assert key_hash(key) not in str(info.value)


def test_plaintext_key_in_env_refuses_startup(clean_env, keys):
    clean_env.setenv("ORBITRA_API_KEYS", f"alice:{keys['alice']}")
    fake = FakeAsk()
    with pytest.raises(ValueError, match=r"ORBITRA_API_KEYS: entry #1") as info:
        with TestClient(create_app(fake)):
            pass
    assert keys["alice"] not in str(info.value)
    assert fake.calls == []


def test_swapped_hash_is_not_echoed():
    digest = key_hash(new_key())  # 64 chars of [0-9a-f]: a valid-looking user id
    with pytest.raises(ValueError, match="entry #1") as info:
        parse_api_keys(f"{digest}:alice")
    assert digest not in str(info.value)


def test_error_message_names_the_entry_position_not_the_user():
    with pytest.raises(ValueError, match=r"entry #2: not a SHA-256 hex digest") as info:
        parse_api_keys(f"alice:{HASH},bob:{HASH[:10]}")
    assert "bob" not in str(info.value)
    assert HASH[:10] not in str(info.value)


# ------------------------------------------------------------------ QuotaSettings.from_env


def test_from_env_defaults(clean_env, keys):
    clean_env.setenv("ORBITRA_API_KEYS", env_value(keys))
    s = QuotaSettings.from_env()
    assert s.api_keys == hashes_of(keys)
    assert (s.rate_limit_per_min, s.token_budget_per_day, s.price_in, s.price_out) == (10, 50_000, 0.0, 0.0)


def test_from_env_reads_values(clean_env, keys):
    clean_env.setenv("ORBITRA_API_KEYS", f"alice:{key_hash(keys['alice'])}")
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
    clean_env.setenv("ORBITRA_API_KEYS", f"alice:{key_hash(keys['alice'])}")
    clean_env.setenv(name, value)
    with pytest.raises(ValueError, match=name) as info:
        QuotaSettings.from_env()
    assert keys["alice"] not in str(info.value)


def test_from_env_missing_keys(clean_env):
    with pytest.raises(ValueError, match="ORBITRA_API_KEYS"):
        QuotaSettings.from_env()


def test_repr_hides_keys(keys):
    s = make_settings(keys)
    for key in keys.values():
        assert key not in repr(s)
        assert key_hash(key) not in repr(s)


# ------------------------------------------------------------------ 401


def _bad_headers(keys):
    alice = keys["alice"]
    other_wrong = "Z" * len(keys["bob"])
    return [
        ({}, "missing"),
        ({"X-API-Key": ""}, "empty"),
        ({"X-API-Key": new_key()}, "wrong"),
        # These two only show that the app does no stripping of its own. Under uvicorn the HTTP parser
        # strips surrounding whitespace from header values first, so there the key authenticates (spec §9).
        ({"X-API-Key": alice + " "}, "trailing-space-unstripped"),
        ({"X-API-Key": " " + alice}, "leading-space-unstripped"),
        ({"X-API-Key": other_wrong}, "same-length-as-bob"),
        ({"X-API-Key": "clé-ünïcødé".encode()}, "non-ascii-utf8"),
        ({"X-API-Key": b"\xe9\xff" * 20}, "non-ascii-latin1"),
        ({"X-API-Key": key_hash(alice)}, "stored-hash-sent-as-key"),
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


def test_every_stored_hash_is_compared_even_after_a_match(keys, monkeypatch):
    calls = []
    real_compare = hmac.compare_digest

    def counting(a, b):
        calls.append(1)
        return real_compare(a, b)

    monkeypatch.setattr(api.hmac, "compare_digest", counting)
    many = {"alice": keys["alice"], **{f"u{i}": new_key() for i in range(4)}}  # alice is the first entry
    r = client(FakeAsk(), make_settings(many)).post("/ask", json={"question": "abc"}, headers={"X-API-Key": keys["alice"]})
    assert r.status_code == 200
    assert len(calls) == len(many)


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
    clean_env.setenv("ORBITRA_API_KEYS", f"alice:{key_hash(keys['alice'])}")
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
        for secret in (key, key_hash(key)):
            assert secret not in caplog.text
            assert secret not in r.text


def test_keys_and_hashes_never_in_success_responses_or_logs(keys, caplog):
    env = Env(keys)
    with caplog.at_level(logging.DEBUG):
        texts = [env.ask().text, env.client.get("/my-usage", headers={"X-API-Key": keys["alice"]}).text]
    for key in keys.values():
        for secret in (key, key_hash(key)):
            assert secret not in caplog.text
            for text in texts:
                assert secret not in text


# ------------------------------------------------------------------ token budget (fake clock, no sleep)


def ts(day: int, hour: int = 12, minute: int = 0, second: float = 0.0) -> float:
    """Epoch seconds for 2026-11-<day> at the given UTC time."""
    return datetime(2026, 11, day, hour, minute, tzinfo=timezone.utc).timestamp() + second


class FakeClock:
    def __init__(self, now: float):
        self.now = now

    def __call__(self) -> float:
        return self.now


class Env:
    """One app with its own store and clock, plus helpers to call it as a given user."""

    def __init__(self, keys, fake=None, *, now: float | None = None, store=None, **settings):
        self.keys = keys
        self.fake = fake or FakeAsk()
        self.clock = FakeClock(ts(28) if now is None else now)
        self.store = store if store is not None else InMemoryUsageStore()
        self.settings = make_settings(keys, **settings)
        self.client = client(self.fake, self.settings, store=self.store, clock=self.clock)

    def ask(self, user="alice", body=None):
        return self.client.post("/ask", json={"question": "abc"} if body is None else body, headers={"X-API-Key": self.keys[user]})

    def usage(self, user="alice"):
        r = self.client.get("/my-usage", headers={"X-API-Key": self.keys[user]})
        assert r.status_code == 200
        return r.json()


BUDGET_BODY = {"detail": "Token budget exhausted."}


def test_budget_checked_before_ask_fn(keys):
    env = Env(keys, token_budget_per_day=100)  # one fake run = 100 + 20 tokens
    assert env.ask().status_code == 200
    r = env.ask()
    assert r.status_code == 429
    assert r.json() == BUDGET_BODY
    assert r.headers["Retry-After"] == "43200"  # 12:00:00 -> midnight
    assert len(env.fake.calls) == 1


def test_budget_minus_one_is_allowed_and_overshoot_recorded(keys):
    env = Env(keys, token_budget_per_day=121)
    assert env.ask().status_code == 200  # 120 used = budget - 1
    assert env.ask().status_code == 200  # allowed, pushes the total to 240
    assert env.usage()["tokens_used"] == 240
    assert env.ask().status_code == 429
    assert len(env.fake.calls) == 2


def test_budget_retry_after_rounds_up_and_resets_at_utc_midnight(keys):
    env = Env(keys, token_budget_per_day=100, now=ts(28, 23, 59, 59))
    assert env.ask().status_code == 200
    env.clock.now = ts(28, 23, 59, 59.2)
    r = env.ask()
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "1"
    env.clock.now = ts(29, 0, 0)
    assert env.ask().status_code == 200
    assert len(env.fake.calls) == 2


def test_budget_429_is_not_counted(keys):
    env = Env(keys, token_budget_per_day=100)
    env.ask()
    for _ in range(3):
        assert env.ask().status_code == 429
    assert env.usage()["requests"] == 1


@pytest.mark.parametrize(
    ("fake", "body", "status"),
    [
        (FakeAsk(), {"question": "  "}, 422),
        (FakeAsk(), {}, 422),
        (FakeAsk(exc=UpstreamError("error")), None, 502),
        (FakeAsk(returns_none=True), None, 504),
        (FakeAsk(exc=RuntimeError("boom")), None, 500),
    ],
    ids=["422-blank", "422-empty", "502", "504", "500"],
)
def test_errors_are_counted_with_zero_tokens(keys, fake, body, status):
    env = Env(keys, fake)
    assert env.ask(body=body).status_code == status
    u = env.usage()
    assert (u["requests"], u["input_tokens"], u["output_tokens"]) == (1, 0, 0)


# ------------------------------------------------------------------ GET /my-usage


def test_my_usage_exact_json(keys):
    env = Env(keys, price_in=2.0, price_out=8.0)
    for _ in range(3):
        assert env.ask().status_code == 200
    expected_cost = cost_usd(QuestionUsage(input_tokens=300, output_tokens=60), 2.0, 8.0, 0)
    assert expected_cost == 0.00108
    assert env.usage() == {
        "user": "alice",
        "day": "2026-11-28",
        "requests": 3,
        "input_tokens": 300,
        "output_tokens": 60,
        "tokens_used": 360,
        "token_budget": 50_000,
        "remaining_tokens": 49_640,
        "cost_usd": expected_cost,
    }


def test_my_usage_new_user_is_zero(keys):
    env = Env(keys, price_in=2.0, price_out=8.0)
    assert env.usage("bob") == {
        "user": "bob",
        "day": "2026-11-28",
        "requests": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "tokens_used": 0,
        "token_budget": 50_000,
        "remaining_tokens": 50_000,
        "cost_usd": 0.0,
    }


def test_my_usage_remaining_clamped_at_zero_and_not_refused(keys):
    env = Env(keys, token_budget_per_day=100)
    env.ask()
    assert env.ask().status_code == 429
    u = env.usage()
    assert (u["tokens_used"], u["remaining_tokens"]) == (120, 0)


def test_my_usage_not_counted(keys):
    env = Env(keys)
    for _ in range(5):
        env.usage()
    assert env.usage()["requests"] == 0


def test_my_usage_needs_a_key(keys):
    env = Env(keys)
    for headers, case in _bad_headers(keys):
        r = env.client.get("/my-usage", headers=headers)
        assert r.status_code == 401, case
        assert r.json() == AUTH_BODY, case
        assert r.headers["WWW-Authenticate"] == "ApiKey", case


def test_my_usage_only_shows_the_caller(keys):
    env = Env(keys)
    env.ask("alice")
    env.ask("alice")
    assert env.usage("bob")["requests"] == 0
    assert env.usage("alice")["requests"] == 2
    assert "alice" not in env.client.get("/my-usage", headers={"X-API-Key": keys["bob"]}).text


def test_my_usage_resets_at_utc_midnight(keys):
    env = Env(keys, now=ts(28, 23, 59, 59))
    env.ask()
    assert env.usage()["requests"] == 1
    env.clock.now = ts(29, 0, 0)
    u = env.usage()
    assert (u["day"], u["requests"], u["tokens_used"], u["remaining_tokens"]) == ("2026-11-29", 0, 0, 50_000)


def test_prices_default_to_zero_cost(keys):
    env = Env(keys)
    env.ask()
    assert env.usage()["cost_usd"] == 0.0


class SpyStore(InMemoryUsageStore):
    def __init__(self):
        super().__init__()
        self.touched: list[str] = []

    def __getattribute__(self, name):
        if not name.startswith("_") and name != "touched":
            object.__getattribute__(self, "touched").append(name)
        return object.__getattribute__(self, name)


def test_health_never_touches_the_store(keys):
    store = SpyStore()
    env = Env(keys, store=store)
    assert env.client.get("/health").status_code == 200
    assert store.touched == []
    env.ask()
    assert store.touched, "the spy must see /ask"


def test_two_apps_share_no_counters(keys):
    a, b = Env(keys), Env(keys)
    a.ask()
    assert a.usage()["requests"] == 1
    assert b.usage()["requests"] == 0


def test_budget_429_does_not_log_the_key(keys, caplog):
    env = Env(keys, token_budget_per_day=100)
    env.ask()
    with caplog.at_level(logging.DEBUG):
        r = env.ask()
    assert r.status_code == 429
    assert "alice" in caplog.text  # the user id may be logged
    for key in keys.values():
        assert key not in caplog.text
        assert key_hash(key) not in caplog.text


# ------------------------------------------------------------------ rate limit (fixed 60 s window)

RATE_BODY = {"detail": "Rate limit exceeded."}
WINDOW_START = ts(28)  # 12:00:00 UTC is a window boundary


def test_rate_limit_nth_passes_n_plus_one_refused(keys):
    env = Env(keys, now=WINDOW_START + 12.5)  # N = 10
    for i in range(10):
        assert env.ask().status_code == 200, i
    r = env.ask()
    assert r.status_code == 429
    assert r.json() == RATE_BODY
    assert r.headers["Retry-After"] == "48"  # 47.5 s to the window end, rounded up
    assert len(env.fake.calls) == 10
    env.clock.now = WINDOW_START + 60
    assert env.ask().status_code == 200
    assert len(env.fake.calls) == 11


def test_rate_retry_after_is_at_least_one(keys):
    env = Env(keys, rate_limit_per_min=1, now=WINDOW_START + 59.5)
    env.ask()
    r = env.ask()
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "1"


def test_rate_limits_are_per_user(keys):
    env = Env(keys, rate_limit_per_min=2)
    env.ask("alice")
    env.ask("alice")
    assert env.ask("alice").status_code == 429
    assert env.ask("bob").status_code == 200


def test_rate_429_is_not_counted_and_does_not_use_the_window(keys):
    env = Env(keys, rate_limit_per_min=2)
    assert [env.ask().status_code for _ in range(5)] == [200, 200, 429, 429, 429]
    assert env.usage()["requests"] == 2
    env.clock.now = WINDOW_START + 61
    assert [env.ask().status_code for _ in range(3)] == [200, 200, 429]
    assert env.usage()["requests"] == 4


def test_rate_limited_422_is_counted_in_the_window(keys):
    env = Env(keys, rate_limit_per_min=1)
    assert env.ask(body={"question": "  "}).status_code == 422
    assert env.ask().status_code == 429


def test_my_usage_is_never_rate_limited(keys):
    env = Env(keys, rate_limit_per_min=1)
    env.ask()
    assert env.ask().status_code == 429
    for _ in range(5):
        assert env.usage()["requests"] == 1


def test_rate_limit_is_checked_before_budget(keys):
    env = Env(keys, rate_limit_per_min=1, token_budget_per_day=100)
    assert env.ask().status_code == 200  # now over budget AND at the rate limit
    r = env.ask()
    assert r.status_code == 429
    assert r.json() == RATE_BODY


def test_rate_429_does_not_log_the_key(keys, caplog):
    env = Env(keys, rate_limit_per_min=1)
    env.ask()
    with caplog.at_level(logging.DEBUG):
        r = env.ask()
    assert r.status_code == 429
    assert "alice" in caplog.text
    for key in keys.values():
        assert key not in caplog.text
        assert key_hash(key) not in caplog.text
