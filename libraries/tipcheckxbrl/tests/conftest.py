"""A store listing the fixture files, a data folder holding them, and no network."""

from __future__ import annotations

import shutil
import socket

import pytest

from xbrltest import FIXTURES, build_store
from tipcheckstore import connect


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Nothing in these tests may reach NSE, or anything else."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def xbrl_store(tmp_path):
    conn = connect(tmp_path / "tipcheck.sqlite")
    build_store(conn)
    return conn


@pytest.fixture
def data_dir(tmp_path):
    """A copy of the fixture data folder, so a test may add or remove a file."""
    target = tmp_path / "data"
    shutil.copytree(FIXTURES / "raw", target / "raw")
    return target
