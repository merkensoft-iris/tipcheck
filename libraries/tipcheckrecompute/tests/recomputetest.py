"""What the recompute tests share: the path setup and a row builder."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "libraries" / "tipcheckstore" / "src"))
sys.path.insert(0, str(ROOT / "libraries" / "tipcheckrecompute" / "src"))

from tipcheckrecompute.financials import NO_FILE_XBRL, FinancialsRow

AT = "2026-12-14T00:00:00+05:30"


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
