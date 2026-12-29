"""The acceptance check: step 5's recomputed answers against the study's own, release by release.

The 550's answers are in `events.csv` (`weighted-selection-breakout/events.csv`, one row per
release); `compare` reads it beside the store and counts, for every step-5 number, the releases
where the two agree (to 0.2%, or exactly for words), differ, or only one of them has a number. It
reads; it writes nothing. Differences go to a CSV so each can be explained by name.
"""

from __future__ import annotations

import calendar
import csv
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .run import VERSIONS

# check, the store's measure, the events.csv column
PAIRS = (
    ("results_quality", "margin_change", "margin_pp"),
    ("results_quality", "other_income_share", "oi_share_pct"),
    ("results_quality", "exceptional_share", "exc_share_pct"),
    ("results_quality", "tax_change", "tax_pp"),
    ("results_quality", "core_profit_yoy", "core_yoy_pct"),
    ("results_quality", "finance_cost_yoy", "fc_yoy_pct"),
    ("results_quality", "borrowings_6m", "debt_6m_pct"),
    ("results_quality", "signs_list", "signs_list"),
    ("balance_sheet", "de", "de"),
    ("balance_sheet", "de_change", "de_ch"),
    ("balance_sheet", "goodwill_share", "goodwill_pct"),
    ("balance_sheet", "ocf_vs_pat", "ocf_pat_pct"),
    ("balance_sheet", "fcf_positive", "fcf_positive"),
    ("balance_sheet", "receivables_gap", "rec_gap_pp"),
    ("valuation", "pe", "pe"),
    ("valuation", "pb", "pb"),
    ("valuation", "ev_ebitda", "ev_ebitda"),
    ("valuation", "pe_vs_own_median", "pe_vs_own"),
)
TOLERANCE = 0.002


@dataclass
class Comparison:
    counts: dict[tuple[str, str], Counter] = field(default_factory=lambda: defaultdict(Counter))
    not_recomputed: Counter = field(default_factory=Counter)
    rows: list[dict[str, str]] = field(default_factory=list)


def quarter_end(quarter: str) -> str:
    """events.csv's `2509` as `2025-09-30`."""
    year, month = 2000 + int(quarter[:2]), int(quarter[2:])
    return date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def _study(column: str, text: str) -> str | float | None:
    if text == "":
        return None
    if column == "signs_list":
        return text
    if column == "fcf_positive":
        return {"1": "yes", "0": "no"}.get(text, text)
    return float(text)


def _ours(measure: sqlite3.Row | None, column: str) -> str | float | None:
    if measure is None or measure["status"] != "ok":
        return "" if column == "signs_list" and measure is not None else None
    if column == "signs_list":
        return "" if measure["text"] == "none" else measure["text"]
    return measure["text"] if column == "fcf_positive" else measure["value"]


def compare(conn: sqlite3.Connection, events_csv: str | Path) -> Comparison:
    out = Comparison()
    companies = {r["value"]: r["company_id"] for r in conn.execute(
        "SELECT value, company_id FROM company_alias WHERE kind = 'nse_symbol'")}
    with open(events_csv, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            company_id = companies.get(row["sym"])
            subject = f"release/{quarter_end(row['quarter'])}/{row['basis']}"
            for check in {p[0] for p in PAIRS}:
                result = conn.execute(
                    "SELECT result_id FROM result WHERE company_id = ? AND check_id = ? AND subject = ?"
                    "   AND version = ?", (company_id, check, subject, VERSIONS[check])).fetchone()
                if result is None:
                    out.not_recomputed[check] += 1
                    continue
                measures = {m["name"]: m for m in conn.execute(
                    "SELECT * FROM measure WHERE result_id = ?", (result["result_id"],))}
                for pair_check, name, column in PAIRS:
                    if pair_check != check:
                        continue
                    theirs, ours = _study(column, row[column]), _ours(measures.get(name), column)
                    if column == "signs_list":
                        theirs = theirs or ""
                    kind = _kind(theirs, ours)
                    out.counts[(check, name)][kind] += 1
                    if kind not in ("agree", "neither"):
                        out.rows.append({"sym": row["sym"], "quarter": row["quarter"], "basis": row["basis"],
                                         "check": check, "measure": name, "study": str(theirs),
                                         "recomputed": str(ours), "kind": kind})
    return out


def _kind(theirs, ours) -> str:
    if theirs is None and ours is None:
        return "neither"
    if theirs is None:
        return "only recomputed"
    if ours is None:
        return "only study"
    if isinstance(theirs, float):
        return "agree" if abs(theirs - ours) <= max(1e-3, abs(theirs) * TOLERANCE) else "differ"
    return "agree" if theirs == ours else "differ"


def write_differences(comparison: Comparison, path: str | Path) -> None:
    fields = ["sym", "quarter", "basis", "check", "measure", "study", "recomputed", "kind"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fields)
        writer.writeheader()
        writer.writerows(comparison.rows)
