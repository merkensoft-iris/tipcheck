"""The quarter's own figures, where the filing reports only a longer period.

Some companies' filings give April to September and nothing for July to September alone. The store
says so: the filing is 6 months long, its figures sit in the context `ytd`, and the quarter's are
`not_in_filing`. A few more give figures whose period nothing on file settles; those are held back.
This is where a card finds out what to show for such a quarter, when it is read; nothing here is
ever stored, and nothing is judged or counted from it.
"""

from __future__ import annotations

import calendar
import sqlite3
from typing import Any

SHOW_DERIVED_QUARTER = True
"""The one switch. False: the quarter reads `not_in_filing`. True: its revenue and profit are worked
out as the half-year less the quarter before it, on the same basis, and labelled so. EPS is
`not_in_filing` either way: the share count can move between the two filings. So is everything in a
filing whose period is not settled."""

DERIVABLE = ("revenue", "profit")

_WHY = {
    6: "this filing gives only half-year figures",
    12: "this filing gives only full-year figures",
    None: "the period this filing's figures cover is not settled",
}


def quarter_figures(conn: sqlite3.Connection, company_id: int) -> dict[str, dict[str, dict[str, Any]]]:
    """By release subject, the measures of each quarter the company's filings do not report alone.

    Each carries as its `reason` why the filing does not give it, a worked-out figure too.
    """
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
        if filing["months"] not in _WHY:
            continue
        missing = "held_back" if filing["months"] is None else "not_in_filing"
        before_end = _quarter_before(period_end)
        before = facts.get((before_end, basis), {}) if filing["months"] == 6 else {}
        out[f"release/{period_end}/{basis}"] = {
            key[1]: _figure(key[1], filing, before, before_end)
            for key in filing
            if key[0] == "quarter" and filing[key][1] == missing
        }
    return out


def _figure(
    name: str, filing: dict[Any, Any], before: dict[Any, Any], before_end: str
) -> dict[str, Any]:
    why = _WHY[filing["months"]]
    whole, whole_status = filing.get(("ytd", name), (None, None))
    earlier, earlier_status = before.get(("quarter", name), (None, None))
    if (
        SHOW_DERIVED_QUARTER and name in DERIVABLE and before.get("months") == 3
        and whole_status == earlier_status == "ok" and whole is not None and earlier is not None
    ):
        month = calendar.month_name[int(before_end[5:7])]
        label = f"half-year less {month}; worked out, not reported"
        return _measure(name, whole - earlier, label, "ok", why)
    return _measure(name, None, None, "not_in_filing", why)


def _measure(name, value, text, status, reason) -> dict[str, Any]:
    return {"name": name, "value": value, "text": text, "status": status, "reason": reason}


def _quarter_before(period_end: str) -> str:
    year, month = int(period_end[:4]), int(period_end[5:7]) - 3
    if month < 1:
        year, month = year - 1, month + 12
    return f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
