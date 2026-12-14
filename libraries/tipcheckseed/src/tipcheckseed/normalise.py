"""Settling the spellings, once, at the load.

A quarter is spelled four ways across the studies (`2609`, `Sep-2026 C`, `30-SEP-2026`,
`SEP-2026`), a time three (`2026-10-26 23:46` with no zone, `21-OCT-2026 17:03:47`, `15 May`
with no year), money two (profit in Rs lakh beside market value in rupees, in the same record),
and a percentage two (`33.98` and `0.3398`). The store holds one of each: ISO dates, ISO 8601
times with `+05:30`, rupees, and percent as percent.
"""

from __future__ import annotations

import calendar
import re
from datetime import date

IST = "+05:30"
LAKH = 100_000.0
CRORE = 10_000_000.0

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    )
}


def quarter_to_period_end(code: str) -> str:
    """`2609` -> `2026-09-30`: the studies' two-digit year and month, as the period's last day."""
    code = code.strip()
    if not re.fullmatch(r"\d{4}", code):
        raise ValueError(f"{code!r} is not a quarter code like 2609")
    year, month = 2000 + int(code[:2]), int(code[2:])
    return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"


def period_end_to_quarter(period_end: str) -> str:
    """`2026-09-30` -> `2609`, for talking back to a study file."""
    return f"{period_end[2:4]}{period_end[5:7]}"


def dmy_to_iso(value: str) -> str:
    """`30-SEP-2026`, `31-Mar-2019` and `12-OCT-2026` -> `2026-09-30`-style ISO dates."""
    day, month, year = value.strip().split("-")
    return f"{int(year):04d}-{_MONTHS[month.upper()[:3]]:02d}-{int(day):02d}"


def iso_date(value: str) -> str:
    """An ISO date left alone, a `30-SEP-2026` converted; anything else is an error, not a guess."""
    value = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value
    return dmy_to_iso(value)


def ist_timestamp(value: str | None) -> str | None:
    """Every study time is IST with the zone left off. Put the zone back, and say so in the text.

    Handles `2026-10-26 23:46`, `2026-10-26 23:46:00`, `21-OCT-2026 17:03:47` and
    `15-Oct-2026 19:05:15`.
    """
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if value.endswith(IST) or value.endswith("Z"):
        return value
    head, _, tail = value.partition(" ")
    clock = tail.strip() or "00:00:00"
    if clock.count(":") == 1:
        clock += ":00"
    return f"{iso_date(head)}T{clock}{IST}"


def lakh_to_rupees(value: float | None) -> float | None:
    """`pat` and `base` are in Rs lakh; the store is in rupees."""
    return None if value is None else value * LAKH


def crore_to_rupees(value: float | None) -> float | None:
    """`mcap_cr` is in Rs crore; the store is in rupees."""
    return None if value is None else value * CRORE


def as_percent(value: float | None) -> float | None:
    """A share written as 0.3398 is the same 33.98% written as a fraction. Store percent.

    Only a value strictly between 0 and 1 is a fraction: 0 and 1 are read as they stand, because
    0% and 1% are both real readings and neither is ambiguous in the files this reads.
    """
    if value is None:
        return None
    return value * 100.0 if 0.0 < value < 1.0 else value


def number(value) -> float | None:
    """A study cell as a number. An empty cell, `n/a` or a dash is *not there*, never 0."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    if text in ("", "n/a", "N/A", "-", "--", "None", "null", "nan"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def word(value) -> str | None:
    """A study cell as text, with the several spellings of "not there" all becoming None."""
    if value is None:
        return None
    text = str(value).strip()
    return None if text in ("", "None", "null") else text


def basis_of(cons: str) -> str:
    """`Consolidated` -> C; `Standalone` and `Non-Consolidated` -> S."""
    key = cons.strip().lower()
    if key.startswith("consolidated"):
        return "C"
    if key.startswith(("standalone", "non-consolidated", "nonconsolidated")):
        return "S"
    raise ValueError(f"{cons!r} is neither a consolidated nor a standalone basis")


_FORMATS = (
    ("INTEGRATED_FILING_NBFC_INDAS", "nbfc"),
    ("NBFC_INDAS", "nbfc"),
    ("INTEGRATED_FILING_BANKING", "banking"),
    ("BANKING", "banking"),
    ("INTEGRATED_FILING_NONINDAS", "nonindas"),
    ("NONINDAS", "nonindas"),
    ("INTEGRATED_FILING_LI", "insurer"),
    ("INTEGRATED_FILING_GI", "insurer"),
    ("IF_INS_COM_IND_AS", "insurer"),
    ("INTEGRATED_FILING_INDAS", "indas"),
    ("INDAS", "indas"),
)


def xbrl_format(file_path: str | None) -> str | None:
    """The taxonomy family, read off the XBRL file's own name. Unknown stays unknown."""
    if not file_path:
        return None
    name = file_path.rsplit("/", 1)[-1].upper()
    for prefix, family in _FORMATS:
        if name.startswith(prefix):
            return family
    return None


def year_for_daymonth(text: str, window_start: str, window_end: str) -> str | None:
    """`15 May` with no year, resolved from the window its own list covers.

    The breakout lists spell a date without its year. The year is the one that puts the date
    inside the list's own window; if two years would, or none does, the date stays unresolved
    rather than being guessed.
    """
    match = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3,})", text.strip())
    if match is None:
        return None
    day, month_name = int(match.group(1)), match.group(2).upper()[:3]
    month = _MONTHS.get(month_name)
    if month is None:
        return None
    candidates = []
    for year in range(int(window_start[:4]), int(window_end[:4]) + 1):
        try:
            candidate = date(year, month, day).isoformat()
        except ValueError:
            continue
        if window_start <= candidate <= window_end:
            candidates.append(candidate)
    return candidates[0] if len(candidates) == 1 else None
