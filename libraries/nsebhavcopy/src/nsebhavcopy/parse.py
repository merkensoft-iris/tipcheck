"""Reading one bhavcopy CSV (NSE's UDiFF layout) into day bars.

Columns are found by name, so a column NSE adds or moves does not matter and one it drops is a
`BadFile`. Every row that gives no bar is counted under a reason; a row that should have given one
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
"""The day NSE retired the old `cm<date>bhav.csv` layout. Earlier dates are refused, not guessed."""

KEPT_SERIES = ("EQ", "BE", "BZ")
"""The main board's share series, in the order preferred when one ISIN has two rows on a day."""

COLUMNS = (
    "TradDt", "ISIN", "TckrSymb", "SctySrs",
    "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol",
)  # fmt: skip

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
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        raise BadFile(f"not the UDiFF layout: no column {', '.join(missing)}")
    at = {name: header.index(name) for name in COLUMNS}

    out = ParsedFile()
    for cells in reader:
        if not cells:
            continue
        out.rows += 1
        line = reader.line_num
        if len(cells) != len(header):
            _unreadable(out, line, f"{len(cells)} cells under {len(header)} columns")
            continue
        row = {name: cells[i].strip() for name, i in at.items()}
        if not row["TradDt"]:
            _unreadable(out, line, "no trade date")
            continue
        if row["TradDt"] != day.isoformat():
            raise BadFile(f"asked for {day}, but line {line} is dated {row['TradDt']}")
        if row["SctySrs"] not in KEPT_SERIES:
            out.skipped[OTHER_SERIES] += 1
            continue
        try:
            bar = _bar(row)
        except ValueError as error:
            _unreadable(out, line, f"{row['TckrSymb']} {row['SctySrs']}: {error}")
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


def _bar(row: dict[str, str]) -> Bar:
    if not _ISIN.fullmatch(row["ISIN"]):
        raise ValueError(f"ISIN {row['ISIN']!r}")
    volume = _number(row, "TtlTradgVol")
    prices = [_number(row, name) for name in ("OpnPric", "HghPric", "LwPric", "ClsPric")]
    open_, high, low, close = prices
    if volume and not (0 < low <= min(open_, close) and max(open_, close) <= high):
        raise ValueError(f"open {open_}, high {high}, low {low}, close {close} do not fit together")
    return Bar(row["ISIN"], row["TckrSymb"], row["SctySrs"], open_, high, low, close, volume)


def _number(row: dict[str, str], name: str) -> float:
    try:
        value = float(row[name])
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} is {row[name]!r}")
    return value


def _unreadable(out: ParsedFile, line: int, why: str) -> None:
    out.skipped[UNREADABLE] += 1
    out.unreadable.append(f"line {line}: {why}")
