"""What a stock is measured against, over the same days: the Nifty, its sector's index, and the
average and the median stock bought the same day.

Not a check: a check asks it. `Benchmarks.read` gathers what this computer holds for one company, and

    days = marks.sessions                       # every session any of the held prices knows
    day = marks.buying_day("2025-02-13T18:05:00+05:30")
    marks.nifty.over(bought, sold)              # percent, or a Gap with its kind and why
    marks.market_over(bought, sold, window)     # tipcheckmarket's Average, or a Gap

Nothing here asks Upstox or NSE, and nothing computes an answer. Every gap is a `Gap`, in the store's
status words, so a check hands it on as it is.

The Nifty is NIFTYBEES, as in the studies, so `_nb` means what it has always meant and the evidence
pack's lines describe it. The sector is NSE's own index of the sector the store holds for the company
(`upstoxday.SECTOR_INDICES`). The average and the median are `tipcheckmarket`'s, from `market.sqlite`
in the data folder when it is there.
"""

from __future__ import annotations

import hashlib
import sqlite3
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Sequence

from tipcheckmarket import FILE_NAME, Average, MarketFile, Missing
from upstoxday import (
    NIFTYBEES, NIFTYBEES_NAME, company_instrument, company_sector, last_finished_session, no_sector_index,
)

from .runner import IST

MARKET_SOURCE = "nse_market_average"
CLOSING_BELL = time(15, 30)
"""A release before it can still be bought at that day's close; one at it or after waits for the next."""
NO_TRADE_SESSIONS = 5
"""A stock that does not trade this long after a release is not bought on it."""


@dataclass(frozen=True)
class Gap:
    """Why a number is not there: a status from the store's vocabulary, and the reason in words."""

    status: str
    reason: str


@dataclass(frozen=True)
class Closes:
    """One instrument's closes and opens by day, oldest first, up to the last finished session."""

    name: str
    series_id: int
    fetched_at: str
    days: list[str]
    closes: dict[str, float]
    opens: dict[str, float]

    def last_close(self, day: str) -> float | None:
        """The close on the day, or the last one before it."""
        at = bisect_right(self.days, day)
        return self.closes[self.days[at - 1]] if at else None

    def over(self, bought: str, sold: str) -> float | Gap:
        """The move from one close to another, in percent. Both days must be there: an index has every one."""
        for day in (bought, sold):
            if day not in self.closes:
                where = (f"start on {self.days[0]}" if day < self.days[0]
                         else f"end on {self.days[-1]}" if day > self.days[-1] else f"have no {day}")
                return Gap("unavailable", f"the prices held for {self.name} {where}")
        return 100 * (self.closes[sold] / self.closes[bought] - 1)


def closes_of(conn: sqlite3.Connection, key: str, name: str, through: str) -> Closes | None:
    """The instrument's current Upstox series up to `through`, or None when none of it is held."""
    series = conn.execute(
        "SELECT series_id, fetched_at FROM price_series WHERE instrument_key = ? AND vendor = 'upstox'"
        " AND interval = 'day' AND adjustment = 'vendor_adjusted' AND superseded_by IS NULL"
        " ORDER BY series_id DESC LIMIT 1", (key,),
    ).fetchone()
    if series is None:
        return None
    bars = conn.execute(
        "SELECT session_date, open, close FROM price_bar WHERE series_id = ? AND session_date <= ? AND close > 0"
        " ORDER BY session_date", (series["series_id"], through)).fetchall()
    if not bars:
        return None
    return Closes(name, series["series_id"], series["fetched_at"], [bar["session_date"] for bar in bars],
                  {bar["session_date"]: bar["close"] for bar in bars}, {bar["session_date"]: bar["open"] for bar in bars})


def first_day(released_at: str) -> str:
    """The first day at whose close a release could be bought, whether or not it is a session."""
    at = datetime.fromisoformat(released_at).astimezone(IST)
    return (at.date() if at.time() < CLOSING_BELL else at.date() + timedelta(days=1)).isoformat()


def split_since(conn: sqlite3.Connection, company_id: int, fetched_at: str, through: str) -> sqlite3.Row | None:
    """A split or bonus that went ex after the prices were pulled, its session now over: they are on
    the old share count."""
    pulled = last_finished_session(datetime.fromisoformat(fetched_at)).isoformat()
    return conn.execute(
        "SELECT kind, ex_date FROM corporate_action WHERE company_id = ? AND kind IN ('split', 'bonus')"
        " AND ex_date > ? AND ex_date <= ? ORDER BY ex_date DESC LIMIT 1", (company_id, pulled, through),
    ).fetchone()


@dataclass
class Benchmarks:
    """A company's own closes, what they are read against, and the sessions they share."""

    stock: Closes | None
    nifty: Closes | None
    sector: Closes | Gap
    sector_name: str | None  # the index's own name; None when the company has none
    market: MarketFile | Missing
    market_source: int | None  # the `source` row that stands for the market file's averages
    sessions: list[str]

    @classmethod
    def read(cls, conn: sqlite3.Connection, company_id: int, data_dir: str | Path, *, through: str, now: str,
             windows: Sequence[int]) -> Benchmarks:
        """What is held for the company, up to `through`. Close it when done: the market file is open.
        `windows` are those whose averages the check will ask for: its answers stand until one of these changes."""
        key = company_instrument(conn, company_id)
        stock = closes_of(conn, key, "this company", through) if key else None
        nifty = closes_of(conn, NIFTYBEES, NIFTYBEES_NAME, through)
        in_store, index = company_sector(conn, company_id)
        if index is not None:
            sector = closes_of(conn, index.key, index.name, through) or Gap(
                "not_computed", f"no prices are held for its sector's index, {index.name}")
        else:
            sector = Gap("unavailable" if in_store is None else "not_applicable", no_sector_index(in_store))
        market = MarketFile.read(data_dir)
        source, held = None, []
        if isinstance(market, MarketFile):
            held = [day for day in market.held() if day <= through]
            source = _market_source(conn, market, now, windows)
        known = (c.days for c in (stock, nifty, sector) if isinstance(c, Closes))
        return cls(stock, nifty, sector, index.name if index else None, market, source,
                   sorted({*held, *(day for days in known for day in days)}))

    def close(self) -> None:
        if isinstance(self.market, MarketFile):
            self.market.close()

    def inputs(self) -> list[tuple[str, int]]:
        """What an answer worked out from these read, for `save_run`."""
        series = [("series", c.series_id) for c in (self.stock, self.nifty, self.sector) if isinstance(c, Closes)]
        return series + ([("source", self.market_source)] if self.market_source is not None else [])

    def buying_day(self, released_at: str | None) -> str | Gap:
        """The session at whose close the stock is bought: the first it traded on once the release was out."""
        if released_at is None:
            return Gap("unavailable", "the store holds no release time for this filing")
        assert self.stock is not None
        at = bisect_left(self.sessions, first_day(released_at))
        if at == len(self.sessions):
            return Gap("too_recent", f"the prices held end on {self.sessions[-1]}, before a session had closed on this release")
        if self.sessions[at] < self.stock.days[0]:
            return Gap("before_price_history", f"the prices held for this company start on {self.stock.days[0]}")
        for day in self.sessions[at:at + NO_TRADE_SESSIONS]:
            if day in self.stock.closes:
                return day
        if self.sessions[at] > self.stock.days[-1]:
            return self.stopped()
        return Gap("unavailable", f"this company did not trade in the {NO_TRADE_SESSIONS} sessions after this release")

    def last_day(self, bought: str, window: int) -> str | Gap:
        """The session `window` sessions after `bought`."""
        at = bisect_left(self.sessions, bought)
        if at + window < len(self.sessions):
            return self.sessions[at + window]
        seen = len(self.sessions) - 1 - at
        return Gap("too_recent", f"needs {window} sessions after {bought}, and {seen} are in")

    def stock_over(self, bought: str, sold: str) -> float | Gap:
        """The stock's own move. A day it did not trade takes its last price, as the average does; past
        the last price held there is none, because a stopped stock and an old pull look the same."""
        assert self.stock is not None
        if sold > self.stock.days[-1]:
            return self.stopped()
        return 100 * (self.stock.last_close(sold) / self.stock.closes[bought] - 1)

    def stopped(self) -> Gap:
        assert self.stock is not None
        return Gap("unavailable", f"the prices held for this company end on {self.stock.days[-1]} while the market's "
                                  "go on: it stopped trading, or its prices need pulling again")

    def sector_over(self, bought: str, sold: str) -> float | Gap:
        return self.sector if isinstance(self.sector, Gap) else self.sector.over(bought, sold)

    def market_gap(self, windows: Sequence[int]) -> Gap | None:
        """Why there is no average at all for one of these windows; None when the market file has them."""
        if isinstance(self.market, MarketFile):
            found = next(filter(None, map(self.market.without, windows)), None)
        else:
            found = self.market
        return found and Gap(found.status, found.reason)

    def market_over(self, bought: str, sold: str, window: int) -> Average | Gap:
        """The average and the median stock over the same days, with how many were averaged and left out."""
        found = self.market if isinstance(self.market, Missing) else self.market.average(bought, window)
        if isinstance(found, Missing):
            return Gap(found.status, found.reason)
        if found.sold != sold:
            return Gap("unavailable", f"NSE's daily files count the {window} sessions to {found.sold}, and the prices held to {sold}")
        return found


def _market_source(conn: sqlite3.Connection, market: MarketFile, now: str, windows: Sequence[int]) -> int:
    """The `source` row for the file's averages over these windows, so that an answer that read them is worked out
    again when they change and not when the file is only loaded again."""
    digest = hashlib.sha256(repr(market.span()).encode())
    for row in market.conn.execute(
            f"SELECT * FROM average WHERE window IN ({', '.join('?' * len(windows))}) ORDER BY bought, window", tuple(windows)):
        digest.update(repr(tuple(row)).encode())
    sha256 = digest.hexdigest()
    row = conn.execute("SELECT source_id FROM source WHERE kind = ? AND sha256 = ?", (MARKET_SOURCE, sha256)).fetchone()
    if row is not None:
        return int(row["source_id"])
    first, last = market.span()
    with conn:
        return int(conn.execute(
            "INSERT INTO source (kind, locator, sha256, fetched_at, outcome, detail) VALUES (?, ?, ?, ?, 'content', ?)",
            (MARKET_SOURCE, FILE_NAME, sha256, now, f"the average and the median stock, from NSE's daily files {first} to {last}"),
        ).lastrowid)
