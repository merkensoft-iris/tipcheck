from __future__ import annotations

import shutil

import pytest

import upstoxtest
from tipcheckstore import connect


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any socket at all fails the test."""
    def refuse(*_, **__):
        raise AssertionError("a test tried to open a socket")
    monkeypatch.setattr("socket.socket.connect", refuse)
    monkeypatch.setattr("socket.create_connection", refuse)


@pytest.fixture(scope="session")
def empty_store(tmp_path_factory):
    """One company and its two ISINs, built once and copied for each test."""
    path = tmp_path_factory.mktemp("store") / "tipcheck.sqlite"
    conn = connect(path)
    with conn:
        conn.execute("INSERT INTO company (company_id, display_name, created_at)"
                     " VALUES (1, 'MADEUP', '2026-12-01T00:00:00+05:30')")
        conn.executemany(
            "INSERT INTO company_alias (company_id, kind, value, valid_from, valid_to)"
            " VALUES (1, 'isin', ?, ?, ?)",
            [("INE000A01019", "2020-01-01", "2026-12-01"), ("INE000A01001", "2026-12-01", None)])
    conn.close()
    return path


@pytest.fixture
def desk(tmp_path, empty_store):
    shutil.copy(empty_store, tmp_path / "tipcheck.sqlite")
    conn = connect(tmp_path / "tipcheck.sqlite")
    yield upstoxtest.Desk(tmp_path, conn)
    conn.close()


@pytest.fixture
def pulled(desk):
    """A desk whose series already holds 1 to 24 December 2026, pulled that evening."""
    desk.upstox.trade(upstoxtest.weekdays("2026-12-01", "2026-12-24"))
    desk.first = desk.refresh()
    desk.upstox.calls.clear()
    return desk
