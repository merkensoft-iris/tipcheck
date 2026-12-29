from __future__ import annotations

import socket

import pytest

import bhavtest  # noqa: F401  (puts the libraries on sys.path)
from tipcheckstore import connect


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Loopback is let through: run in one pytest with the sidecar's suite, this reaches it too."""
    connect_, lookup = socket.socket.connect, socket.getaddrinfo

    def connect_locally(self, address):
        assert address[0] == "127.0.0.1", f"a test tried to reach {address}"
        return connect_(self, address)

    def look_up_locally(host, *args, **kwargs):
        assert host == "127.0.0.1", f"a test tried to reach {host}"
        return lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect_locally)
    monkeypatch.setattr(socket, "getaddrinfo", look_up_locally)


@pytest.fixture
def store(tmp_path):
    return connect(tmp_path / "tipcheck.sqlite")
