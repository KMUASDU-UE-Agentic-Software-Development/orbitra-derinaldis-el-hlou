"""
quotas.py — per-user API keys and quota settings. Spec: specs/per-user-quotas-api-keys.md

    ORBITRA_API_KEYS=user1:key1,user2:key2     required, no default anywhere
    ORBITRA_RATE_LIMIT_PER_MIN=10              requests per user per 60 s window
    ORBITRA_TOKEN_BUDGET_PER_DAY=50000         input + output tokens per user per UTC day
    PRICE_CHAT_IN_PER_1M / PRICE_CHAT_OUT_PER_1M   USD per 1M tokens, for GET /my-usage

Every error message names the variable and the problem, and NEVER contains a key value.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol

Clock = Callable[[], float]  # epoch seconds (wall clock: days are UTC days)

KEYS_VAR = "ORBITRA_API_KEYS"
RATE_VAR = "ORBITRA_RATE_LIMIT_PER_MIN"
BUDGET_VAR = "ORBITRA_TOKEN_BUDGET_PER_DAY"
PRICE_IN_VAR = "PRICE_CHAT_IN_PER_1M"
PRICE_OUT_VAR = "PRICE_CHAT_OUT_PER_1M"

MIN_KEY_LENGTH = 32
_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def parse_api_keys(raw: str | None) -> dict[str, str]:
    """'user1:key1,user2:key2' -> {user: key}. Raises ValueError with a key-free message."""
    if raw is None or not raw.strip():
        raise ValueError(f"{KEYS_VAR}: not set (expected 'user1:key1,user2:key2')")
    keys: dict[str, str] = {}
    seen_keys: set[str] = set()
    for position, item in enumerate(raw.split(","), start=1):
        item = item.strip()
        if not item:
            continue
        user, sep, key = item.partition(":")  # split on the FIRST ':'; a key may contain ':'
        # The user part is not echoed until it is known to be a valid id (it could be a pasted key).
        if not sep:
            raise ValueError(f"{KEYS_VAR}: item {position} has no ':' between user and key")
        if not _USER_ID.fullmatch(user):
            raise ValueError(f"{KEYS_VAR}: item {position} has an invalid user id (expected [A-Za-z0-9_-]{{1,64}})")
        if not key:
            raise ValueError(f"{KEYS_VAR}: key for user '{user}' is empty")
        if len(key) < MIN_KEY_LENGTH:
            raise ValueError(f"{KEYS_VAR}: key for user '{user}' is shorter than {MIN_KEY_LENGTH} characters")
        if any(c.isspace() for c in key):
            raise ValueError(f"{KEYS_VAR}: key for user '{user}' contains whitespace")
        if user in keys:
            raise ValueError(f"{KEYS_VAR}: user '{user}' is listed more than once")
        if key in seen_keys:
            raise ValueError(f"{KEYS_VAR}: key for user '{user}' is already used by another user")
        keys[user] = key
        seen_keys.add(key)
    if not keys:
        raise ValueError(f"{KEYS_VAR}: no 'user:key' pair found")
    return keys


def _int_env(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name}: must be an integer >= 1 (got {raw!r})") from None
    if value < 1:
        raise ValueError(f"{name}: must be an integer >= 1 (got {raw!r})")
    return value


def _price_env(env: Mapping[str, str], name: str) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name}: must be a number >= 0 (got {raw!r})") from None
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name}: must be a number >= 0 (got {raw!r})")
    return value


@dataclass(frozen=True)
class QuotaSettings:
    api_keys: dict[str, str] = field(repr=False)  # user -> key; never in a repr, log or response
    rate_limit_per_min: int = 10
    token_budget_per_day: int = 50_000
    price_in: float = 0.0
    price_out: float = 0.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> QuotaSettings:
        """Read and validate the environment. Raises ValueError (key-free message) on any problem."""
        env = os.environ if env is None else env
        return cls(
            api_keys=parse_api_keys(env.get(KEYS_VAR)),
            rate_limit_per_min=_int_env(env, RATE_VAR, 10),
            token_budget_per_day=_int_env(env, BUDGET_VAR, 50_000),
            price_in=_price_env(env, PRICE_IN_VAR),
            price_out=_price_env(env, PRICE_OUT_VAR),
        )


# ---------------------------------------------------------------------------
# Usage store: in memory, one process. Counters are keyed by (user, UTC day), so a new day starts
# from zero without any background job. A restart resets everything (spec §3).
# ---------------------------------------------------------------------------

_DAY = 86_400


def utc_day(now: float) -> str:
    return datetime.fromtimestamp(now, tz=timezone.utc).date().isoformat()


def seconds_to_utc_midnight(now: float) -> int:
    """Whole seconds until the next UTC midnight, rounded up, at least 1 (Retry-After)."""
    next_midnight = (math.floor(now / _DAY) + 1) * _DAY  # epoch days are UTC days
    return max(1, math.ceil(next_midnight - now))


@dataclass
class DayUsage:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def tokens_used(self) -> int:
        return self.input_tokens + self.output_tokens


class UsageStore(Protocol):
    def count_request(self, user: str, now: float) -> None: ...
    def day_usage(self, user: str, now: float) -> DayUsage: ...
    def add_tokens(self, user: str, now: float, input_tokens: int, output_tokens: int) -> None: ...


class InMemoryUsageStore:
    """Synchronous on purpose: no await inside an operation, so each one is atomic on the event loop."""

    def __init__(self) -> None:
        self._days: dict[tuple[str, str], DayUsage] = {}

    def _day(self, user: str, now: float) -> DayUsage:
        return self._days.setdefault((user, utc_day(now)), DayUsage())

    def count_request(self, user: str, now: float) -> None:
        self._day(user, now).requests += 1

    def day_usage(self, user: str, now: float) -> DayUsage:
        found = self._days.get((user, utc_day(now)))
        return DayUsage() if found is None else DayUsage(found.requests, found.input_tokens, found.output_tokens)

    def add_tokens(self, user: str, now: float, input_tokens: int, output_tokens: int) -> None:
        day = self._day(user, now)
        day.input_tokens += input_tokens
        day.output_tokens += output_tokens
