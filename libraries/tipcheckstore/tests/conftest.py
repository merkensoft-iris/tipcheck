"""A small store with just enough in it to exercise the save routine's rules."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "libraries" / "tipcheckstore" / "src"))

from tipcheckstore import connect  # noqa: E402

SEED_DIR = ROOT / "seed" / "2026-12-v1"
AT = "2026-12-14T00:00:00+05:30"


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


def add_source(conn, kind: str, locator: str, sha: str | None, at: str = AT) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO source (kind, locator, sha256, fetched_at) VALUES (?,?,?,?)",
            (kind, locator, sha, at),
        )
    return int(cur.lastrowid)


def add_filing(conn, source_id: int, period_end: str, basis: str = "C", revision: str = "original") -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO filing (company_id, kind, period_end, basis, revision, source_id)"
            " VALUES (1, 'results', ?, ?, ?, ?)",
            (period_end, basis, revision, source_id),
        )
    return int(cur.lastrowid)


def add_series(conn, instrument: str, fetched_at: str, supersedes: int | None = None) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
            " VALUES (?, 'upstox', 'vendor_adjusted', ?)",
            (instrument, fetched_at),
        )
        series_id = int(cur.lastrowid)
        if supersedes is not None:
            conn.execute(
                "UPDATE price_series SET superseded_by = ? WHERE series_id = ?",
                (series_id, supersedes),
            )
    return series_id
