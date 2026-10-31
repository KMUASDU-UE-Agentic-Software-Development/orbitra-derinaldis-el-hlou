"""The suite itself must stay offline: this test proves the guard in conftest.py works."""

from __future__ import annotations

import socket

import pytest

from tests.conftest import NetworkAccessError


def test_network_is_blocked_in_tests():
    with pytest.raises(NetworkAccessError):
        socket.create_connection(("192.0.2.1", 443), timeout=1)
