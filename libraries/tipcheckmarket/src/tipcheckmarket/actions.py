"""Splits and bonuses out of NSE's corporate-actions list, and the changes of ISIN.

NSE's list has no ratio column, only its own short text ("FV SPLT FRM RS 10 TO RE 1", "BONUS 1:1",
"BON 1:2/SPLIT RS2 TO RE1"), cut at about 25 characters until October 2025. `ratio` reads the text
or says it cannot: a ratio whose end is cut off is unreadable, never guessed.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from nsebhavcopy import KEPT_SERIES

_BONUS = re.compile(r"\bBON(?:US)?[-\s]*(\d+)\s*:\s*(\d+)")
_FROM_TO = r"\s*(?:FRM)?\s*(?:R[SE]\.?)?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*TO\s*(?:R[SE]\.?)?\s*(\d+(?:\.\d+)?)"
_SPLIT = re.compile(r"SPL?I?T" + _FROM_TO)
_CONSOLIDATION = re.compile(r"(?:CNSLDATN|CONSOLIDATION)[-\s]*" + _FROM_TO)
_NAMED = re.compile(r"SPL?I?T|\bBON(?:US)?\b|\bBON(?:US)?[-\s]*\d|CNSLDATN|CONSOLIDATION")
_NOT_SHARES = re.compile(r"NCRPS|DEBT")
"""A bonus of preference shares or debentures: it leaves the number of ordinary shares alone."""


@dataclass(frozen=True)
class Ratio:
    """`factor` is how many shares one becomes: 2 for a 1:1 bonus, 0.1 for ten made into one."""

    kind: str  # split | bonus | consolidation, or two joined with +
    factor: float


@dataclass(frozen=True)
class Action:
    symbol: str  # as it was on the day of listing
    ex_date: str
    purpose: str


@dataclass(frozen=True)
class IsinChange:
    first_date: str  # the first session under the new ISIN
    old: str
    new: str


def names_an_action(purpose: str) -> bool:
    """Whether the text is about a split, a bonus or a consolidation, readable or not."""
    return bool(_NAMED.search(purpose.upper()))


def ratio(purpose: str) -> Ratio | None:
    """The ratio in NSE's text, or None when it gives none that changes the number of shares.

    A split and a bonus in one text multiply.
    """
    text = purpose.upper()
    if _NOT_SHARES.search(text):
        return None
    kinds, factor = [], 1.0
    if found := _BONUS.search(text):
        new, held = int(found[1]), int(found[2])
        if not new or not held:
            return None
        kinds.append("bonus")
        factor *= (new + held) / held
    for kind, pattern in (("split", _SPLIT), ("consolidation", _CONSOLIDATION)):
        if found := pattern.search(text):
            before, after = float(found[1]), float(found[2])
            if not before or not after:
                return None
            kinds.append(kind)
            factor *= before / after
        elif kind == "split" and re.search(r"SPL?I?T", text):
            return None  # a split whose ratio is cut off; a bonus beside it is half the story
    return Ratio("+".join(kinds), factor) if kinds else None


class BadList(ValueError):
    """The file is not the list it was taken for."""


def read_actions(path: Path) -> tuple[list[Action], str | None]:
    """The splits, bonuses and consolidations of main-board shares that NSE still listed at the
    ex-date, and the last day NSE's list was read for. One that NSE dropped before its ex-date was
    moved or withdrawn, and did not happen that day."""
    wanted = ("symbol", "series", "ex_date", "purpose", "last_listed", "listed_at_ex")
    found, through = set(), None
    for row in _rows(path, wanted):
        through = max(through or "", _day(path, row["last_listed"]))
        if (
            row["listed_at_ex"] == "yes"
            and set(row["series"].split()) & set(KEPT_SERIES)
            and names_an_action(row["purpose"])
        ):
            found.add(Action(row["symbol"].strip(), _day(path, row["ex_date"]), row["purpose"].strip()))
    return sorted(found, key=lambda a: (a.ex_date, a.symbol, a.purpose)), through


def read_isin_changes(path: Path) -> list[IsinChange]:
    wanted = ("first_date_new_isin", "old_isin", "new_isin")
    return [
        IsinChange(_day(path, row["first_date_new_isin"]), row["old_isin"], row["new_isin"])
        for row in _rows(path, wanted)
    ]


def _rows(path: Path, wanted: tuple[str, ...]):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [name for name in wanted if name not in (reader.fieldnames or ())]
        if missing:
            raise BadList(f"{path.name} has no column {', '.join(missing)}")
        yield from reader


def _day(path: Path, text: str) -> str:
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise BadList(f"{path.name}: {text!r} is not a date") from None
