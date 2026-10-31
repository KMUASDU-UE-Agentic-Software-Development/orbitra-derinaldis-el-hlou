"""Shared fixtures. Rule of this suite: tests NEVER touch the network and NEVER call a real LLM.

The autouse fixture below makes any outgoing socket connection fail loudly, so a test
that accidentally calls Azure, Groq or GitHub breaks instead of silently spending tokens.
"""

from __future__ import annotations

import socket

import pytest


class NetworkAccessError(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def guard(self, address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if host in ("127.0.0.1", "::1", "localhost"):  # in-process test servers only
            return real_connect(self, address, *args, **kwargs)
        raise NetworkAccessError(f"Tests must not use the network (tried to reach {address!r})")

    real_connect = socket.socket.connect
    monkeypatch.setattr(socket.socket, "connect", guard)
    yield
