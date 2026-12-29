"""What the recompute tests share: where they put `tipcheckstore` and `tipcheckrecompute` on
sys.path, and the row and filing builders.

Kept out of conftest.py, following the sibling packages' own tests/storetest.py and
tests/seedtest.py: a conftest a test file imports can collide with another package's conftest
when both are collected in one pytest run."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for package in ("tipcheckstore", "tipcheckrecompute"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

from tipcheckrecompute.financials import NO_FILE_XBRL, FinancialsRow

AT = "2026-12-14T00:00:00+05:30"


def add_shareholding_filing(
    conn, company_id: int, period_end: str, broadcast_at: str, *,
    total_shares=None, promoter_shares=None, promoter_pct=None,
    enc_status: str = "number", enc_shares=None, pledge_shares=None, ndu_shares=None,
) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO source (kind, locator, fetched_at) VALUES ('nse_shp_xbrl', ?, ?)",
            (f"shp/{company_id}/{period_end}/{broadcast_at}.xml", AT),
        )
        source_id = int(cur.lastrowid)
        cur = conn.execute(
            "INSERT INTO filing (company_id, kind, period_end, broadcast_at, source_id)"
            " VALUES (?, 'shareholding', ?, ?, ?)",
            (company_id, period_end, broadcast_at, source_id),
        )
        filing_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO shareholding (filing_id, as_of, total_shares, promoter_shares,"
            " promoter_pct, enc_status, enc_shares, pledge_shares, ndu_shares) VALUES (?,?,?,?,?,?,?,?,?)",
            (filing_id, period_end, total_shares, promoter_shares, promoter_pct, enc_status, enc_shares,
             pledge_shares, ndu_shares),
        )
    return filing_id


def row(
    symbol: str,
    period_end: str,
    basis: str = "C",
    *,
    profit: float | None,
    revenue: float | None = 1_000_000.0,
    eps: float | None = 1.0,
    file: str = "xbrl/SYM/file.xml",
    quarter_context: str | None = "yes",
) -> FinancialsRow:
    """One `financials.csv` row, with sensible defaults for everything the method ignores."""
    return FinancialsRow(
        symbol=symbol,
        source="integrated",
        period_end=date.fromisoformat(period_end),
        basis=basis,
        kind="Original",
        audited="Un-Audited",
        broadcast="",
        xbrl=NO_FILE_XBRL if not file else "https://nsearchives.nseindia.in/corporate/xbrl/x",
        file=file,
        eps=eps,
        revenue=revenue,
        profit=profit,
        board="",
        quarter_context=quarter_context,
    )
