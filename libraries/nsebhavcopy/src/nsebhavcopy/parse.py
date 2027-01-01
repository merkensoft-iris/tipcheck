"""Reading one bhavcopy CSV into day bars, in either of the two layouts NSE has used: UDiFF, from
8 July 2024, and the older `cm<DDMONYYYY>bhav.csv` before it.

The header says which layout a file is in. Columns are found by name, so a column NSE adds or moves
does not matter and one it drops is a `BadFile`. Every row that gives no bar is counted under a reason; a row that should have given one
and could not be read is also listed with its line number.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

FIRST_DATE = date(2024, 7, 8)
"""The day NSE retired the older `cm<date>bhav.csv` layout. The fetch asks for no earlier date."""

KEPT_SERIES = ("EQ", "BE", "BZ")
"""The main board's share series, in the order preferred when one ISIN has two rows on a day."""

UDIFF = {
    "date": "TradDt", "isin": "ISIN", "symbol": "TckrSymb", "series": "SctySrs",
    "open": "OpnPric", "high": "HghPric", "low": "LwPric", "close": "ClsPric",
    "volume": "TtlTradgVol",
}  # fmt: skip
OLDER = {
    "date": "TIMESTAMP", "isin": "ISIN", "symbol": "SYMBOL", "series": "SERIES",
    "open": "OPEN", "high": "HIGH", "low": "LOW", "close": "CLOSE",
    "volume": "TOTTRDQTY",
}  # fmt: skip
"""What each layout calls the columns read here."""

PREVIOUS = ("PrvsClsgPric", "PREVCLOSE")
"""The close of the security's last session, as NSE wrote it: not adjusted for a split or a bonus."""

_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

OTHER_SERIES = "another series"
RIGHTS = "rights entitlement"
NO_TRADE = "no trade that day"
SECOND_ROW = "second row for the ISIN"
UNREADABLE = "did not parse"

_ISIN = re.compile(r"IN[A-Z0-9]{9}[0-9]")


class BadFile(ValueError):
    """The file as a whole is not the day's data: the wrong date, or not this layout."""


@dataclass(frozen=True)
class Bar:
    isin: str
    symbol: str
    series: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    previous_close: float | None = None  # None when the file gives none


@dataclass
class ParsedFile:
    bars: dict[str, Bar] = field(default_factory=dict)  # by ISIN
    skipped: Counter[str] = field(default_factory=Counter)  # reason -> rows
    unreadable: list[str] = field(default_factory=list)  # "line 12: ..."
    rows: int = 0


def parse_csv(data: bytes, day: date) -> ParsedFile:
    """The bars in `data`, which must be `day`'s file."""
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"), newline=""))
    try:
        return _parse(reader, day)
    except csv.Error as error:
        raise BadFile(f"not a readable CSV: {error}") from error


def _parse(reader, day: date) -> ParsedFile:
    header = [name.strip() for name in next(reader, [])]
    layout = OLDER if "TIMESTAMP" in header else UDIFF
    missing = [name for name in layout.values() if name not in header]
    if missing:
        kind = "older" if layout is OLDER else "UDiFF"
        raise BadFile(f"not the {kind} layout: no column {', '.join(missing)}")
    at = {ours: header.index(name) for ours, name in layout.items()}
    previous = next((header.index(name) for name in PREVIOUS if name in header), None)

    out = ParsedFile()
    dated: dict[str, date | None] = {}  # a file repeats one date on every row
    for cells in reader:
        if not cells:
            continue
        out.rows += 1
        line = reader.line_num
        if len(cells) != len(header):
            _unreadable(out, line, f"{len(cells)} cells under {len(header)} columns")
            continue
        when = cells[at["date"]].strip()
        if not when:
            _unreadable(out, line, "no trade date")
            continue
        if when not in dated:
            dated[when] = _date(when)
        if dated[when] != day:
            raise BadFile(f"asked for {day}, but line {line} is dated {when}")
        if cells[at["series"]].strip() not in KEPT_SERIES:
            out.skipped[OTHER_SERIES] += 1
            continue
        row = {ours: cells[i].strip() for ours, i in at.items()}
        try:
            bar = _bar(row, layout, None if previous is None else cells[previous])
        except ValueError as error:
            _unreadable(out, line, f"{row['symbol']} {row['series']}: {error}")
            continue
        if bar.isin[7:9] == "20":  # NSE trades these in BE for a few days; they are not shares
            out.skipped[RIGHTS] += 1
        elif bar.volume == 0:
            out.skipped[NO_TRADE] += 1
        elif bar.isin in out.bars:
            out.skipped[SECOND_ROW] += 1
            out.bars[bar.isin] = min(bar, out.bars[bar.isin], key=_preference)
        else:
            out.bars[bar.isin] = bar
    if not out.bars:
        raise BadFile(f"no share traded in any of its {out.rows} rows")
    return out


def _preference(bar: Bar):
    return KEPT_SERIES.index(bar.series), -bar.volume, bar.symbol


def _bar(row: dict[str, str], layout: dict[str, str], previous: str | None) -> Bar:
    if not _ISIN.fullmatch(row["isin"]):
        raise ValueError(f"ISIN {row['isin']!r}")
    open_, high, low, close, volume = (
        _number(row[name], layout[name]) for name in ("open", "high", "low", "close", "volume")
    )
    if volume and not (0 < low <= min(open_, close) and max(open_, close) <= high):
        raise ValueError(f"open {open_}, high {high}, low {low}, close {close} do not fit together")
    return Bar(
        row["isin"], row["symbol"], row["series"], open_, high, low, close, volume, _previous(previous)
    )


def _number(text: str, column: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{column} is {text!r}")
    return value


def _previous(text: str | None) -> float | None:
    """The previous close, or None: no bar is lost for want of it."""
    try:
        value = float(text or "")
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def _date(text: str) -> date | None:
    """`2024-07-08`; in the older layout `01-JAN-2018`, and `13-Jul-20` in one file. None otherwise."""
    try:
        if text[:4].isdigit():
            return date.fromisoformat(text)
        day, month, year = text.split("-")
        full = int(year) + (2000 if len(year) == 2 else 0)
        return date(full, _MONTHS.index(month.upper()) + 1, int(day))
    except ValueError:
        return None


def _unreadable(out: ParsedFile, line: int, why: str) -> None:
    out.skipped[UNREADABLE] += 1
    out.unreadable.append(f"line {line}: {why}")
