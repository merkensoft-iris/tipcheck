"""The quarter's own figures, where the filing reports only a longer period.

Some companies' filings give April to September and nothing for July to September alone. The store
says so: the filing is 6 months long, its figures sit in the context `ytd`, and the quarter's are
`not_in_filing`. This is where a card finds out what to show for that quarter, when it is read;
nothing here is ever stored.
"""

from __future__ import annotations

import calendar
import sqlite3
from typing import Any

SHOW_DERIVED_QUARTER = False
"""The one switch. False: the quarter reads `not_in_filing`. True: its revenue and profit are worked
out as the half-year less the quarter before it, on the same basis, and labelled so. EPS is
`not_in_filing` either way: the share count can move between the two filings."""

DERIVABLE = ("revenue", "profit")

_MONTHS = {6: "six months", 12: "twelve months"}


def quarter_figures(conn: sqlite3.Connection, company_id: int) -> dict[str, dict[str, dict[str, Any]]]:
    """By release subject, the measures of each quarter the company's filings do not report alone."""
    facts: dict[tuple[str, str], dict[str, Any]] = {}
    for row in conn.execute(
        "SELECT f.period_end, f.basis, f.period_months, x.concept, x.context, x.value, x.status"
        "  FROM filing f JOIN filing_fact x USING (filing_id)"
        " WHERE f.company_id = ? AND f.kind = 'results' ORDER BY f.filing_id",
        (company_id,),
    ):
        filing = facts.setdefault((row["period_end"], row["basis"]), {"months": row["period_months"]})
        filing[row["context"], row["concept"]] = (row["value"], row["status"])
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for (period_end, basis), filing in facts.items():
        if filing["months"] not in _MONTHS:
            continue
        before_end = _quarter_before(period_end)
        before = facts.get((before_end, basis), {}) if filing["months"] == 6 else {}
        out[f"release/{period_end}/{basis}"] = {
            key[1]: _figure(key[1], filing, before, period_end, before_end)
            for key in filing
            if key[0] == "quarter" and filing[key][1] == "not_in_filing"
        }
    return out


def _figure(
    name: str, filing: dict[Any, Any], before: dict[Any, Any], period_end: str, before_end: str
) -> dict[str, Any]:
    whole, whole_status = filing.get(("ytd", name), (None, None))
    earlier, earlier_status = before.get(("quarter", name), (None, None))
    if (
        SHOW_DERIVED_QUARTER and name in DERIVABLE and before.get("months") == 3
        and whole_status == earlier_status == "ok" and whole is not None and earlier is not None
    ):
        month = calendar.month_name[int(before_end[5:7])]
        return _measure(name, whole - earlier, f"half-year less {month}", "ok", None)
    return _measure(
        name, None, None, "not_in_filing",
        f"it reports only the {_MONTHS[filing['months']]} to {_words(period_end)}",
    )


def _measure(name, value, text, status, reason) -> dict[str, Any]:
    return {"name": name, "value": value, "text": text, "status": status, "reason": reason}


def _quarter_before(period_end: str) -> str:
    year, month = int(period_end[:4]), int(period_end[5:7]) - 3
    if month < 1:
        year, month = year - 1, month + 12
    return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"


def _words(period_end: str) -> str:
    return f"{int(period_end[8:10])} {calendar.month_abbr[int(period_end[5:7])]} {period_end[:4]}"
