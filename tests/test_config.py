"""LLM client configuration (orbitra/agent/config.py). Clients are built, never called."""

import pytest

from orbitra.agent import config


@pytest.fixture
def openai_provider(monkeypatch):
    monkeypatch.setattr(config, "PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "dummy-key-for-tests")
    monkeypatch.delenv("LLM_TIMEOUT_S", raising=False)
    monkeypatch.delenv("LLM_MAX_RETRIES", raising=False)


@pytest.mark.parametrize("async_", [False, True])
def test_client_has_explicit_default_timeout_and_retries(openai_provider, async_):
    client = config.get_client(async_=async_)
    assert client.timeout == 60.0
    assert client.max_retries == 2


def test_client_limits_come_from_env(openai_provider, monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_S", "15")
    monkeypatch.setenv("LLM_MAX_RETRIES", "0")
    client = config.get_client(async_=True)
    assert client.timeout == 15.0
    assert client.max_retries == 0


def test_empty_values_use_the_defaults(openai_provider, monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_S", "")
    monkeypatch.setenv("LLM_MAX_RETRIES", " ")
    client = config.get_client()
    assert client.timeout == 60.0
    assert client.max_retries == 2


def test_limits_apply_to_every_provider(openai_provider, monkeypatch):
    monkeypatch.setattr(config, "PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "dummy-key-for-tests")
    monkeypatch.setenv("LLM_TIMEOUT_S", "20")
    client = config.get_client(async_=True)
    assert client.timeout == 20.0
    assert client.max_retries == 2


@pytest.mark.parametrize("value", ["abc", "0", "-1"])
def test_invalid_timeout_is_refused(openai_provider, monkeypatch, value):
    monkeypatch.setenv("LLM_TIMEOUT_S", value)
    with pytest.raises(RuntimeError, match="LLM_TIMEOUT_S"):
        config.get_client()


@pytest.mark.parametrize("value", ["x", "-1", "1.5"])
def test_invalid_max_retries_is_refused(openai_provider, monkeypatch, value):
    monkeypatch.setenv("LLM_MAX_RETRIES", value)
    with pytest.raises(RuntimeError, match="LLM_MAX_RETRIES"):
        config.get_client()


def test_default_provider_is_the_course_proxy(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert config.DEFAULT_PROVIDER == "openai"
    assert config._provider() == "openai"


def test_default_provider_matches_env_example():
    # .env.example (never .env) is the documented setup: the code default must agree with it
    lines = (config.LAB_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    values = [line.split("=", 1)[1].strip() for line in lines if line.startswith("LLM_PROVIDER=")]
    assert values == [config.DEFAULT_PROVIDER]
