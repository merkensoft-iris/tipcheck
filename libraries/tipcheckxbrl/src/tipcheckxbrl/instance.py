"""One results XBRL instance, read into the four sets of figures the v4 method uses.

NSE's results templates (SEBI's Ind AS, banking, NBFC, insurer and non-Ind AS families) put every
figure on a context, and the method reads four of them:

- **the quarter**: SEBI/NSE's `OneD` context when it is a quarter's length (80-100 days), else a
  context ending on the period end that is. Some older files reference `OneD` without defining
  it; it is taken as the quarter (`quarter_context = assumed-OneD`), as `nsefilings` does.
  A `OneD` longer than a quarter (a half-yearly filing) is never the quarter.
- **the year to date**: a context starting on the financial year's first day
  (`DateOfStartOfFinancialYear`) and ending on the period end. In a first quarter it is the
  quarter itself. The cash flow statement is read only from here: an older template that dates
  its "year to date" column as the quarter has no year-to-date figures at all, which is what v4
  recorded as "cash flow not tagged".
- **the balance sheet**: instants on the period end.
- **the words**: `OneD`'s text facts (the audit opinion, the financial year's start).

Only contexts without a dimension (no segment, no member) are read, so a segment's revenue never
stands in for the company's. Values are as filed: NSE's instances carry rupees whatever their
"level of rounding" says.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

QUARTER_DAYS = (80, 100)  # exclusive bounds, end minus start, as nsefilings has them


@dataclass(frozen=True)
class Instance:
    """The figures of one filing, by the context they were filed on."""

    period_end: str
    quarter: dict[str, float] = field(default_factory=dict)
    ytd: dict[str, float] = field(default_factory=dict)
    balance: dict[str, float] = field(default_factory=dict)
    words: dict[str, str] = field(default_factory=dict)
    fy_start: str | None = None
    quarter_context: str = "no"  # yes | assumed-OneD | not-quarter | no

    @property
    def has_balance_sheet(self) -> bool:
        """A Q1 or Q3 filing carries a handful of instants but no balance sheet."""
        return any(k in self.balance for k in ("Equity", "Assets", "CapitalAndLiabilities"))


class NotAnInstance(ValueError):
    """The file is not an XBRL instance this reader can parse."""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _days(start: str | None, end: str | None) -> int | None:
    if not (start and end):
        return None
    try:
        return (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days
    except ValueError:
        return None


def _is_quarter(days: int | None) -> bool:
    return days is not None and QUARTER_DAYS[0] < days < QUARTER_DAYS[1]


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def read_instance(path: str | Path, period_end: str) -> Instance:
    """Read the file at `path` as the filing for `period_end` (ISO date)."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise NotAnInstance(f"{path}: {exc}") from None
    if _local(root.tag) != "xbrl":
        raise NotAnInstance(f"{path}: the root element is {_local(root.tag)!r}, not xbrl")

    periods: dict[str, dict[str, str]] = {}
    for ctx in root.iter():
        if _local(ctx.tag) != "context":
            continue
        if any(_local(x.tag) in ("explicitMember", "typedMember") for x in ctx.iter()):
            continue
        periods[ctx.get("id") or ""] = {
            _local(x.tag): (x.text or "").strip()[:10]
            for x in ctx.iter()
            if _local(x.tag) in ("startDate", "endDate", "instant")
        }

    facts: dict[str, dict[str, str]] = {}
    for el in root:
        ref = el.get("contextRef")
        text = (el.text or "").strip()
        if ref and text:
            facts.setdefault(ref, {}).setdefault(_local(el.tag), text)

    oned = facts.get("OneD", {})
    fy_start = (oned.get("DateOfStartOfFinancialYear") or "")[:10] or None

    # The quarter's context, by nsefilings' rule (its xbrl.py), so the two never disagree on
    # which figures are the quarter's.
    oned_days = None
    if "OneD" in periods:
        oned_days = _days(periods["OneD"].get("startDate"), periods["OneD"].get("endDate"))
    if oned_days is None:
        oned_days = _days(oned.get("DateOfStartOfReportingPeriod"), oned.get("DateOfEndOfReportingPeriod"))
    oned_long = oned_days is not None and not _is_quarter(oned_days)
    quarter_id, quarter_context = None, "no"
    if "OneD" in periods and not oned_long:
        quarter_id, quarter_context = "OneD", "yes"
    else:
        for cid, p in periods.items():
            if p.get("endDate") == period_end and _is_quarter(_days(p.get("startDate"), period_end)):
                quarter_id, quarter_context = cid, "yes"
                break
    if quarter_id is None and not oned_long and "OneD" in facts:
        quarter_id, quarter_context = "OneD", "assumed-OneD"
    if quarter_id is None and oned_long:
        quarter_context = "not-quarter"

    def numbers(cid: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for name, text in facts.get(cid, {}).items():
            value = _number(text)
            if value is not None:
                out[name] = value
        return out

    quarter = numbers(quarter_id) if quarter_id else {}
    ytd: dict[str, float] = {}
    balance: dict[str, float] = {}
    for cid, p in periods.items():
        if fy_start and p.get("startDate") == fy_start and p.get("endDate") == period_end:
            for name, value in numbers(cid).items():
                ytd.setdefault(name, value)
        if p.get("instant") == period_end:
            for name, value in numbers(cid).items():
                balance.setdefault(name, value)
    words = {name: text for name, text in oned.items() if _number(text) is None}
    return Instance(
        period_end=period_end,
        quarter=quarter,
        ytd=ytd,
        balance=balance,
        words=words,
        fy_start=fy_start,
        quarter_context=quarter_context,
    )
