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
