"""One results XBRL instance, read into the four sets of figures the v4 method uses.

NSE's results templates (SEBI's Ind AS, banking, NBFC, insurer and non-Ind AS families) put every
figure on a context, and the method reads four of them:

- **the quarter**: SEBI/NSE's `OneD` context when it is a quarter's length (80-100 days), else a
  context ending on the period end that is. Some older files reference `OneD` without defining
  it; it is taken as the quarter (`quarter_context = assumed-OneD`), as `nsefilings` does.
  A `OneD` longer than a quarter (a half-yearly filing) is not the quarter, unless the caller says
  the filing is settled at three months: then the dates are wrong and `OneD`'s figures are the
  quarter's (`quarter_context = settled`), and never the year to date.
- **the year to date**: a context starting on the financial year's first day
  (`DateOfStartOfFinancialYear`) and ending on the period end. In a first quarter it is the
  quarter itself. The cash flow statement is read only from here: an older template that dates
  its "year to date" column as the quarter has no year-to-date figures at all, which is what v4
  recorded as "cash flow not tagged".
- **the balance sheet**: instants on the period end.
- **the words**: `OneD`'s text facts (the audit opinion, the financial year's start).

The settled length is handed in (`settled_months`), never looked up here. It decides only where the
file's dates are longer than the quarter it is settled at, or where the file states no dates. Where
the two contradict each other in any other way, the file's reading stands and `disagreement` says so.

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
    quarter_context: str = "no"  # yes | assumed-OneD | settled | not-quarter | no
    disagreement: str | None = None  # where the file and the settled length contradict each other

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


def read_instance(path: str | Path, period_end: str, settled_months: int | None = None) -> Instance:
    """Read the file at `path` as the filing for `period_end` (ISO date).

    `settled_months` is how long a period its figures are known to cover (3, 6 or 12), or None to
    go by the file's own dates alone.
    """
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

    disagreement = None
    if settled_months == 3 and quarter_context == "not-quarter":
        if oned_days >= QUARTER_DAYS[1] and "OneD" in facts:
            quarter_id, quarter_context = "OneD", "settled"
        else:
            disagreement = f"settled as a quarter, but the file's main period is {oned_days} days"
    elif settled_months in (6, 12) and quarter_id is not None:
        if quarter_context == "assumed-OneD" and oned_days is None:
            quarter_id, quarter_context = None, "not-quarter"
        else:
            disagreement = f"settled at {settled_months} months, but the file gives a quarter's figures"
    elif settled_months in (6, 12) and oned_long and round(oned_days / 30.4) != settled_months:
        disagreement = f"settled at {settled_months} months, but the file's main period is {oned_days} days"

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
        misdated = quarter_context == "settled" and cid == quarter_id
        if not misdated and fy_start and p.get("startDate") == fy_start and p.get("endDate") == period_end:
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
        disagreement=disagreement,
    )
