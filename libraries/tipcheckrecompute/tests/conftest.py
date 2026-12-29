"""A small store: NAZARA (company_id 1) for the pledge recompute, AADHARHFC (company_id 3) for
the results-direction recompute. company_id 2 is left free for tests that add their own company
(test_pledges.py's OTHERCO)."""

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
        conn.execute(
            "INSERT INTO company (company_id, display_name, created_at) VALUES (3, 'AADHARHFC', ?)",
            (AT,),
        )
        conn.execute(
            "INSERT INTO company_alias (company_id, kind, value) VALUES (3, 'nse_symbol', 'AADHARHFC')"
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


def add_filing(
    conn: sqlite3.Connection, company_id: int, period_end: str, basis: str = "C", months: int | None = 3
) -> int:
    """A results filing for `period_end`, with its own source row - mirrors tipcheckstore's own
    `storetest.add_filing`, but keyed by company and period so a test can add several quickly."""
    with conn:
        cur = conn.execute(
            "INSERT INTO source (kind, locator, fetched_at) VALUES ('nse_results_xbrl', ?, ?)",
            (f"xbrl/{company_id}/{period_end}-{basis}.xml", AT),
        )
        source_id = int(cur.lastrowid)
        cur = conn.execute(
            "INSERT INTO filing (company_id, kind, period_end, period_months, basis, source_id)"
            " VALUES (?, 'results', ?, ?, ?, ?)",
            (company_id, period_end, months, basis, source_id),
        )
    return int(cur.lastrowid)
