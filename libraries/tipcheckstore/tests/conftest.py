"""A small store with just enough in it to exercise the save routine's rules."""

from __future__ import annotations

import sqlite3

import pytest

from storetest import AT, add_source
from tipcheckstore import connect


@pytest.fixture
def store(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "tipcheck.sqlite")
    with conn:
        conn.execute(
            "INSERT INTO company (company_id, display_name, created_at) VALUES (1, 'NAZARA', ?)",
            (AT,),
        )
        conn.execute(
            "INSERT INTO company_alias (company_id, kind, value) VALUES (1, 'nse_symbol', 'NAZARA')"
        )
        conn.executemany(
            "INSERT INTO check_def (check_id, version, title, card_order, params)"
            " VALUES (?,?,?,?,?)",
            [
                ("vs_market", "study:results-reaction-18-v4-forward", "Against the market", 5, "{}"),
                ("vs_market", "1.0.0", "Against the market", 5, "{}"),
                ("vs_market", "1.1.0", "Against the market", 5, "{}"),
            ],
        )
        conn.executemany(
            "INSERT INTO measure_def (name, label, unit, check_id) VALUES (?,?,?,?)",
            [
                ("fwd21_x_nb", "Against the market over 21 sessions", "pct", "vs_market"),
                ("fwd63_x_nb", "Against the market over 63 sessions", "pct", "vs_market"),
            ],
        )
    return conn


@pytest.fixture
def source(store) -> int:
    return add_source(store, "study_file", "rows4_15.json", "aaaa")

