"""Where a valuation's close comes from: an interface the price layer fills.

The valuation is struck on the last close before the release — the last session strictly before
the release's calendar date, as v4 did (NAZARA's release of 14 Feb 2025, after the close, is
priced on 13 Feb). The price layer (Upstox day bars, `price_series`/`price_bar`, a slice of its
own) is not built yet, so the run takes any object with `close_before`:

    class Prices(Protocol):
        def close_before(self, company_id: int, day: str) -> Price | None: ...

`NoPrices` is the default: it answers None for every release, so no valuation is written — the
study's answer stays current and the run says why. When the price layer lands, it hands the run an
object that reads `price_bar` for the company's current `price_series` and returns
`Price(session_date, close, series_id)`; the series id becomes one of the answer's inputs, so a
full re-pull after a split (a new series) re-prices the answer and keeps the old one in its trail.
`StorePrices` below is that object, ready for the bars to arrive.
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
    """Closes from the store's own day bars: the company's current (not superseded) series."""

    reason = "no close in the store's day bars before the release"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def close_before(self, company_id: int, day: str) -> Price | None:
        row = self.conn.execute(
            "SELECT b.session_date, b.close, s.series_id"
            "  FROM company_alias a"
            "  JOIN price_series s ON s.instrument_key = a.value AND s.superseded_by IS NULL"
            "  JOIN price_bar b ON b.series_id = s.series_id"
            " WHERE a.company_id = ? AND a.kind = 'upstox_key' AND s.interval = 'day'"
            "   AND b.session_date < ? AND b.close IS NOT NULL"
            " ORDER BY b.session_date DESC, s.series_id DESC LIMIT 1",
            (company_id, day),
        ).fetchone()
        if row is None:
            return None
        return Price(row["session_date"], row["close"], row["series_id"])
