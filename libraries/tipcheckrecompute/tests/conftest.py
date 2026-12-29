"""A small store, just big enough to exercise the pledge recompute."""

from __future__ import annotations

import sqlite3

import pytest

from recomputetest import AT
from tipcheckstore import connect


@pytest.fixture
def store(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "tipcheck.sqlite")
    with conn:
        conn.execute(
            "INSERT INTO company (company_id, display_name, created_at) VALUES (1, 'NAZARA', ?)",
            (AT,),
        )
        conn.executemany(
            "INSERT INTO measure_def (name, label, unit, check_id) VALUES (?,?,?,?)",
            [
                ("promoter_pct", "Promoters' holding", "pct", "shareholding"),
                ("promoter_change", "Promoters' holding, change on the previous filing", "pp", "shareholding"),
                ("encumbered_pct_of_promoter", "Encumbered (pledged or otherwise), as a share of the promoters' holding", "pct", "shareholding"),
                ("encumbered_pct_of_all", "Encumbered (pledged or otherwise), as a share of all shares", "pct", "shareholding"),
                ("encumbered_change", "Encumbered share of all shares, change on the previous filing", "pp", "shareholding"),
            ],
        )
    return conn
