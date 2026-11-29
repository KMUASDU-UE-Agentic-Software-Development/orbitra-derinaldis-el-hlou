"""
quotas.py — per-user API keys and quota settings. Spec: specs/per-user-quotas-api-keys.md

    ORBITRA_API_KEYS=user1:<sha256 hex of key1>,user2:<sha256 hex of key2>
                                               required, no default anywhere; keys are never stored in clear text
    ORBITRA_RATE_LIMIT_PER_MIN=10              requests per user per 60 s window
    ORBITRA_TOKEN_BUDGET_PER_DAY=50000         input + output tokens per user per UTC day
    PRICE_CHAT_IN_PER_1M / PRICE_CHAT_OUT_PER_1M   USD per 1M tokens, for GET /my-usage

Every error message names the variable, the entry position and the problem. It NEVER contains a hash or
key value, nor the user part of an entry.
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

_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def parse_api_keys(raw: str | None) -> dict[str, str]:
    """'user1:<sha256 hex>,user2:<sha256 hex>' -> {user: sha256 hex}. Raises ValueError with a value-free message."""
    if raw is None or not raw.strip():
        raise ValueError(f"{KEYS_VAR}: not set (expected 'user1:<sha256 hex of key1>,user2:<sha256 hex of key2>')")
    hashes: dict[str, str] = {}
    first_entry_of_hash: dict[str, int] = {}
    first_entry_of_user: dict[str, int] = {}
    for position, item in enumerate(raw.split(","), start=1):
        item = item.strip()
        if not item:
            continue
        user, sep, digest = item.partition(":")
        # Entries are named by position only, NEVER by their user part: a hash pasted in the wrong order
        # (<hash>:alice) passes the user-id pattern, since hex digits are valid user-id characters.
        where = f"{KEYS_VAR}: entry #{position}"
        if not sep:
            raise ValueError(f"{where} has no ':' between user and key hash")
        if not _USER_ID.fullmatch(user):
            raise ValueError(f"{where}: invalid user id (expected [A-Za-z0-9_-]{{1,64}})")
        if not digest:
            raise ValueError(f"{where}: key hash is empty")
        if not _SHA256_HEX.fullmatch(digest):
            raise ValueError(
                f"{where}: not a SHA-256 hex digest (expected 64 lowercase hex characters: "
                "store sha256(key), never the key)"
            )
        if user in first_entry_of_user:
            raise ValueError(f"{where}: same user as entry #{first_entry_of_user[user]}")
        if digest in first_entry_of_hash:
            raise ValueError(f"{where}: same key hash as entry #{first_entry_of_hash[digest]}")
        hashes[user] = digest
        first_entry_of_user[user] = position
        first_entry_of_hash[digest] = position
    if not hashes:
        raise ValueError(f"{KEYS_VAR}: no 'user:<sha256 hex>' pair found")
    return hashes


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
    api_keys: dict[str, str] = field(repr=False)  # user -> sha256 hex of the key; never in a repr, log or response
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
# Usage store: in memory, one process. Counters are keyed by (user, UTC day) and (user, window start),
# so a new day or window starts from zero without any background job. A restart resets everything (spec §3).
# ---------------------------------------------------------------------------

_DAY = 86_400
WINDOW_SECONDS = 60


def window_start(now: float) -> float:
    return math.floor(now / WINDOW_SECONDS) * WINDOW_SECONDS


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
    def rate_retry_after(self, user: str, now: float, limit: int) -> int | None: ...
    def count_request(self, user: str, now: float) -> None: ...
    def day_usage(self, user: str, now: float) -> DayUsage: ...
    def add_tokens(self, user: str, now: float, input_tokens: int, output_tokens: int) -> None: ...


class InMemoryUsageStore:
    """Synchronous on purpose: no await inside an operation, so each one is atomic on the event loop."""

    def __init__(self) -> None:
        self._days: dict[tuple[str, str], DayUsage] = {}
        self._windows: dict[str, tuple[float, int]] = {}  # user -> (window start, requests in it): one per user

    def rate_retry_after(self, user: str, now: float, limit: int) -> int | None:
        """None when one more request fits in the caller's current window, else Retry-After seconds."""
        start = window_start(now)
        seen_start, count = self._windows.get(user, (start, 0))
        if seen_start != start or count < limit:
            return None
        return max(1, math.ceil(start + WINDOW_SECONDS - now))

    def _day(self, user: str, now: float) -> DayUsage:
        return self._days.setdefault((user, utc_day(now)), DayUsage())

    def count_request(self, user: str, now: float) -> None:
        """Count one request in the rate window and in the day."""
        start = window_start(now)
        seen_start, count = self._windows.get(user, (start, 0))
        self._windows[user] = (start, count + 1 if seen_start == start else 1)
        self._day(user, now).requests += 1

    def day_usage(self, user: str, now: float) -> DayUsage:
        found = self._days.get((user, utc_day(now)))
        return DayUsage() if found is None else DayUsage(found.requests, found.input_tokens, found.output_tokens)

    def add_tokens(self, user: str, now: float, input_tokens: int, output_tokens: int) -> None:
        day = self._day(user, now)
        day.input_tokens += input_tokens
        day.output_tokens += output_tokens
