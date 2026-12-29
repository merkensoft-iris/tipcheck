"""`financials.csv`: every results filing of the 550, parsed and grouped for the recompute.

No network: this module only reads the local CSV the fleet already harvested (manifest.csv's
first nine columns, plus eps/revenue/profit/board/quarter_context). Money is already in rupees
(docs/store.md); nothing here converts a unit.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

NO_FILE_XBRL = "https://nsearchives.nseindia.in/corporate/xbrl/-"
"""The harvest's own placeholder locator for a release listed with no XBRL file."""

_BASIS = {"Consolidated": "C", "Standalone": "S", "Non-Consolidated": "S"}


@dataclass(frozen=True)
class FinancialsRow:
    """One row of `financials.csv`: one results filing, as the harvester read it."""

    symbol: str
    source: str
    period_end: date
    basis: str  # 'C' or 'S'
    kind: str
    audited: str
    broadcast: str
    xbrl: str
    file: str
    eps: float | None
    revenue: float | None
    profit: float | None
    board: str
    quarter_context: str | None

    @property
    def has_file(self) -> bool:
        return bool(self.file) and self.xbrl != NO_FILE_XBRL

    @property
    def has_data(self) -> bool:
        return self.profit is not None and self.revenue is not None


def _parse_date(text: str) -> date:
    for fmt in ("%d-%b-%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised period_end {text!r}")


def _parse_number(text: str) -> float | None:
    text = text.strip()
    return float(text) if text else None


def _parse_basis(text: str) -> str:
    try:
        return _BASIS[text]
    except KeyError:
        raise ValueError(f"unrecognised basis {text!r}") from None


def load_financials(path: str | Path) -> list[FinancialsRow]:
    """Every row of `financials.csv`, in file order."""
    rows: list[FinancialsRow] = []
    with open(path, newline="", encoding="utf-8") as f:
        for line in csv.DictReader(f):
            rows.append(
                FinancialsRow(
                    symbol=line["symbol"],
                    source=line["source"],
                    period_end=_parse_date(line["period_end"]),
                    basis=_parse_basis(line["cons"]),
                    kind=line["kind"],
                    audited=line["audited"],
                    broadcast=line["broadcast"],
                    xbrl=line["xbrl"],
                    file=line["file"],
                    eps=_parse_number(line["eps"]),
                    revenue=_parse_number(line["revenue"]),
                    profit=_parse_number(line["profit"]),
                    board=line["board"],
                    quarter_context=line["quarter_context"] or None,
                )
            )
    return rows


def group_by_symbol(rows: list[FinancialsRow]) -> dict[str, list[FinancialsRow]]:
    by_symbol: dict[str, list[FinancialsRow]] = defaultdict(list)
    for row in rows:
        by_symbol[row.symbol].append(row)
    return dict(by_symbol)


def two_period_files(rows: list[FinancialsRow]) -> dict[tuple[str, str], list[FinancialsRow]]:
    """Every XBRL file listed against more than one period (the harvest's own defect).

    Keyed by (symbol, file); docs/store.md's correction rule holds the earlier period back,
    because the file's figures belong to the later one.
    """
    by_file: dict[tuple[str, str], list[FinancialsRow]] = defaultdict(list)
    for row in rows:
        if row.file:
            by_file[(row.symbol, row.file)].append(row)
    return {key: group for key, group in by_file.items() if len(group) > 1}


def held_back_periods(rows: list[FinancialsRow]) -> dict[tuple[str, str, date], date]:
    """The earlier period of each two-period file, mapped to the later period it really belongs to."""
    held: dict[tuple[str, str, date], date] = {}
    for group in two_period_files(rows).values():
        periods = sorted({row.period_end for row in group})
        if len(periods) < 2:
            continue
        later = periods[-1]
        for row in group:
            if row.period_end != later:
                held[(row.symbol, row.basis, row.period_end)] = later
    return held
