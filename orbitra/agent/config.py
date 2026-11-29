"""
config.py — LLM provider configuration.

The whole lab speaks the OpenAI *Chat Completions* format, which is the lingua
franca of tool calling. Every provider below exposes that format, so the same
agent code runs on any of them: switch provider = change one line in .env.

    LLM_PROVIDER=openai      -> DEFAULT, as in .env.example: the course proxy (OPENAI_BASE_URL,
                                OPENAI_MODEL), or ANY OpenAI-compatible server (Ollama, vLLM, LM Studio...)
    LLM_PROVIDER=groq        -> Groq (fallback if the proxy is down: free tier, your own key from session 2)
    LLM_PROVIDER=azure       -> Azure OpenAI deployment (only with your own resource)
    LLM_PROVIDER=anthropic   -> Claude through Anthropic's OpenAI-compatible endpoint

Every client gets an explicit timeout and retry count: LLM_TIMEOUT_S (default 60 s per
request) and LLM_MAX_RETRIES (default 2).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from openai import AsyncAzureOpenAI, AsyncOpenAI, AzureOpenAI, OpenAI

# .env lives at the root of the project (the folder that contains orbitra/)
LAB_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(LAB_ROOT / ".env")

# Must match LLM_PROVIDER in .env.example (tests/test_config.py checks it).
DEFAULT_PROVIDER = "openai"


def _provider() -> str:
    return os.getenv("LLM_PROVIDER", DEFAULT_PROVIDER).strip().lower()


PROVIDER = _provider()

ANTHROPIC_OPENAI_COMPAT_URL = "https://api.anthropic.com/v1/"
GROQ_OPENAI_COMPAT_URL = "https://api.groq.com/openai/v1"


def _require(var: str) -> str:
    value = os.getenv(var)
    if not value:
        raise RuntimeError(
            f"Missing environment variable {var} (provider '{PROVIDER}'). "
            f"Copy .env.example to .env at the project root and fill it in."
        )
    return value


# Explicit limits on every model request (the SDK default timeout is ~10 minutes).
# The timeout applies to ONE request and the client retries on top of it, so one agent turn
# can wait up to about timeout x (max_retries + 1); a run makes up to MAX_TURNS such calls.
DEFAULT_TIMEOUT_S = 60.0
DEFAULT_MAX_RETRIES = 2


def _client_options() -> dict:
    """timeout / max_retries for the client, read at call time from LLM_TIMEOUT_S / LLM_MAX_RETRIES.
    Empty or unset -> default; invalid -> RuntimeError (fail loudly, never a silent 10-minute wait)."""
    raw_timeout = os.getenv("LLM_TIMEOUT_S", "").strip()
    raw_retries = os.getenv("LLM_MAX_RETRIES", "").strip()
    try:
        timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_S
    except ValueError:
        timeout = -1.0
    if not timeout > 0:  # also rejects nan
        raise RuntimeError(f"LLM_TIMEOUT_S must be a number of seconds > 0, got {raw_timeout!r}.")
    if raw_retries and not raw_retries.isdigit():
        raise RuntimeError(f"LLM_MAX_RETRIES must be an integer >= 0, got {raw_retries!r}.")
    max_retries = int(raw_retries) if raw_retries else DEFAULT_MAX_RETRIES
    return {"timeout": timeout, "max_retries": max_retries}


def get_model_name() -> str:
    """Name passed as `model=` in API calls (for Azure: the *deployment* name)."""
    if PROVIDER == "azure":
        return _require("AZURE_OPENAI_DEPLOYMENT")
    if PROVIDER == "groq":
        return os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    if PROVIDER == "anthropic":
        return os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5")
    if PROVIDER == "openai":
        return _require("OPENAI_MODEL")
    raise ValueError(f"Unknown LLM_PROVIDER: {PROVIDER!r} (expected openai | groq | azure | anthropic)")


def get_client(async_: bool = False) -> OpenAI | AsyncOpenAI:
    """Return an OpenAI-compatible client for the configured provider.

    async_=False -> used by step 1 (hand-written loop, synchronous)
    async_=True  -> used by the OpenAI Agents SDK (steps 2 and 3)
    """
    if PROVIDER == "azure":
        kwargs = dict(
            azure_endpoint=_require("AZURE_OPENAI_ENDPOINT"),
            api_key=_require("AZURE_OPENAI_API_KEY"),
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            **_client_options(),
        )
        return AsyncAzureOpenAI(**kwargs) if async_ else AzureOpenAI(**kwargs)

    if PROVIDER == "groq":
        kwargs = dict(api_key=_require("GROQ_API_KEY"), base_url=GROQ_OPENAI_COMPAT_URL, **_client_options())
        return AsyncOpenAI(**kwargs) if async_ else OpenAI(**kwargs)

    if PROVIDER == "anthropic":
        kwargs = dict(api_key=_require("ANTHROPIC_API_KEY"), base_url=ANTHROPIC_OPENAI_COMPAT_URL, **_client_options())
        return AsyncOpenAI(**kwargs) if async_ else OpenAI(**kwargs)

    if PROVIDER == "openai":
        # OPENAI_API_KEY and OPENAI_BASE_URL are read from the environment by the SDK.
        # Local servers (Ollama...) accept any non-empty key.
        kwargs = dict(api_key=os.getenv("OPENAI_API_KEY", "not-needed-for-local-servers"), **_client_options())
        return AsyncOpenAI(**kwargs) if async_ else OpenAI(**kwargs)

    raise ValueError(f"Unknown LLM_PROVIDER: {PROVIDER!r} (expected openai | groq | azure | anthropic)")


def describe() -> str:
    """One-line summary, printed at startup so you always know what you are calling."""
    try:
        return f"provider={PROVIDER} model={get_model_name()}"
    except Exception as exc:  # noqa: BLE001
        return f"provider={PROVIDER} (misconfigured: {exc})"
