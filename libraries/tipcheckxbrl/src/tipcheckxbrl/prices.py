"""Where a valuation's close comes from: an interface the price layer fills.

The valuation is struck on the last close before the release — the last session strictly before
the release's calendar date, as v4 did (NAZARA's release of 14 Feb 2025, after the close, is
priced on 13 Feb). The price layer (Upstox day bars in `price_series`/`price_bar`, a slice of its
own) is not in this branch, so the run takes any object with `close_before`:

    class Prices(Protocol):
        def close_before(self, company_id: int, day: str) -> Price | None: ...

`NoPrices` is the default: it answers None for every release, so no valuation is written — the
study's answer stays current and the run says why. `StorePrices` is the object the run takes once
the bars are in the store: the close from the company's current (not superseded) series, the
series id (an input of the answer, so a re-pull after a split re-prices it and keeps the old
answer in its trail) and, for a vendor-adjusted series, the date it is adjusted to, so the share
count is carried to the same date (`shares.py`).
"""

from __future__ import annotations

import sqlite3
from typing import Protocol

from .method import Price

NO_PRICES_WHY = "no close before the release: the price layer (Upstox day bars) is not built yet"


class Prices(Protocol):
    def close_before(self, company_id: int, day: str) -> Price | None:
        """The last close on a session strictly before `day` (ISO date), or None."""


class NoPrices:
    """The price layer is not there yet: nothing can be priced."""

    reason = NO_PRICES_WHY

    def close_before(self, company_id: int, day: str) -> Price | None:
        return None


class StorePrices:
    """Closes from the store's day bars, on the company's own `NSE_EQ|<ISIN>` series.

    A company whose ISIN changed (NAZARA's was re-issued at its split) has a series per ISIN; the
    one listed for the day is preferred, then the newest.
    """

    reason = "no close in the store's day bars before the release"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def close_before(self, company_id: int, day: str) -> Price | None:
        row = self.conn.execute(
            "SELECT b.session_date, b.close, s.series_id, s.adjustment, s.fetched_at"
            "  FROM company_alias a"
            "  JOIN price_series s ON s.instrument_key = 'NSE_EQ|' || a.value AND s.superseded_by IS NULL"
            "  JOIN price_bar b ON b.series_id = s.series_id"
            " WHERE a.company_id = ? AND a.kind = 'isin' AND s.interval = 'day'"
            "   AND b.session_date < ? AND b.close IS NOT NULL"
            " ORDER BY (ifnull(a.valid_from, '') <= b.session_date"
            "           AND (a.valid_to IS NULL OR b.session_date <= a.valid_to)) DESC,"
            "          b.session_date DESC, s.series_id DESC LIMIT 1",
            (company_id, day),
        ).fetchone()
        if row is None:
            return None
        adjusted_to = row["fetched_at"][:10] if row["adjustment"] == "vendor_adjusted" else None
        return Price(row["session_date"], row["close"], row["series_id"], adjusted_to)
