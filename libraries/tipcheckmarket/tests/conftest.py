from __future__ import annotations

import socket

import pytest

import markettest  # noqa: F401  (puts the libraries on sys.path)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Nothing here asks anyone anything. Loopback is let through: run in one pytest with the
    sidecar's suite, this reaches it too."""
    connect, lookup = socket.socket.connect, socket.getaddrinfo

    def connect_locally(self, address):
        assert address[0] == "127.0.0.1", f"a test tried to reach {address}"
        return connect(self, address)

    def look_up_locally(host, *args, **kwargs):
        assert host == "127.0.0.1", f"a test tried to reach {host}"
        return lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect_locally)
    monkeypatch.setattr(socket, "getaddrinfo", look_up_locally)
