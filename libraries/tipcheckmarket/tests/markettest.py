"""What these tests share: a made-up market, written out as NSE's daily files in both layouts.

No price, company or date here is real. Not in conftest.py, because the other libraries' tests have a
conftest of their own."""

from __future__ import annotations

import csv
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for package in ("tipcheckstore", "nsebhavcopy", "tipcheckmarket"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

from tipcheckmarket.actions import Action, IsinChange
from tipcheckmarket.rule import Session

UDIFF = "TradDt,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol"
OLDER = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,"
CHANGED_LAYOUT = date(2024, 7, 8)

START = date(2024, 7, 1)  # a Monday, one week before NSE changed the layout


def isin(name: str, issue: int = 1) -> str:
    """A made-up ordinary share's ISIN: `isin("ALPHA")`, and its next issue after a split."""
    return f"INE{name[:4]:X<4}01{issue:02d}{len(name) % 10}"


def weekdays(count: int, start: date = START) -> list[date]:
    days = []
    while len(days) < count:
        if start.weekday() < 5:
            days.append(start)
        start += timedelta(days=1)
    return days


def sessions(closes: dict[str, list[float | None]], isins: dict[str, list[str]] | None = None) -> list[Session]:
    """A market from each symbol's closes, a day at a time; None is a day it did not trade."""
    days = weekdays(len(next(iter(closes.values()))))
    out = []
    for at, day in enumerate(days):
        traded = [name for name in closes if closes[name][at] is not None]
        shares = [((isins or {}).get(name, [isin(name)] * len(days))[at], name) for name in traded]
        out.append(Session(day.isoformat(), shares, [closes[name][at] for name in traded]))
    return out


def listed(symbol: str, at: int, purpose: str) -> Action:
    return Action(symbol, weekdays(at + 1)[at].isoformat(), purpose)


def changed(at: int, old: str, new: str) -> IsinChange:
    return IsinChange(weekdays(at + 1)[at].isoformat(), old, new)


class Folder:
    """A folder of NSE's files, as someone would have downloaded it."""

    def __init__(self, path: Path):
        self.path = path
        path.mkdir(parents=True)

    def market(self, market: list[Session], *, leave_out: tuple[int, ...] = ()) -> None:
        """One zipped file a session, in the layout of its date, with true previous closes."""
        last: dict[str, float] = {}
        for at, session in enumerate(market):
            rows = [(isin_, name, close, last.get(name, close))
                    for (isin_, name), close in zip(session.shares, session.closes)]  # fmt: skip
            if at not in leave_out:
                self.day(date.fromisoformat(session.day), rows)
            last.update((name, close) for _, name, close, _ in rows)

    def day(self, day: date, rows, *, extra: tuple[str, ...] = (), name: str | None = None) -> Path:
        if day < CHANGED_LAYOUT:
            stem = f"cm{day:%d%b%Y}bhav.csv".upper().replace("CM", "cm", 1).replace("BHAV.CSV", "bhav.csv")
            lines = [OLDER] + [f"{s},EQ,{c},{c},{c},{c},{c},{p},10,1,{day:%d-%b-%Y},1,{i},".upper()
                               for i, s, c, p in rows]  # fmt: skip
        else:
            stem = f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv"
            lines = [UDIFF] + [f"{day},{i},{s},EQ,{c},{c},{c},{c},{p},10" for i, s, c, p in rows]
        text = "\n".join([*lines, *extra]) + "\n"
        if name is not None:
            path = self.path / name
            path.write_text(text)
            return path
        path = self.path / str(day.year) / f"{stem}.zip"
        path.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(stem, text)
        return path

    def lists(self, actions=(), changes=(), through: str = "2030-01-01") -> None:
        """`actions` are (symbol, series, ex-date, purpose, listed_at_ex)."""
        self._csv("corporate-actions.csv",
                  ["symbol", "series", "ex_date", "purpose", "last_listed", "listed_at_ex"],
                  [(s, e, d, p, through, y) for s, e, d, p, y in actions])  # fmt: skip
        self._csv("isin-changes-derived.csv", ["first_date_new_isin", "old_isin", "new_isin"], changes)

    def _csv(self, name: str, header: list[str], rows) -> None:
        with open(self.path / name, "w", newline="") as handle:
            csv.writer(handle).writerows([header, *rows])
