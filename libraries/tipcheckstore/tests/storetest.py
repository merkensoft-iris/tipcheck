"""What the store tests share: the paths, the time stamp and the helpers that add a row.

These live here rather than in conftest.py because the seed tests have a conftest of their
own, and a test that imports `conftest` would get whichever was loaded first."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "libraries" / "tipcheckstore" / "src"))

SEED_DIR = ROOT / "seed" / "2026-12-v1"
AT = "2026-12-14T00:00:00+05:30"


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
