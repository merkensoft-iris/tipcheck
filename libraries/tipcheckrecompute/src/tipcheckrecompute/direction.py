"""Results direction, pure: design-report.md section 2.10 step 1 (the v2 method).

"Profit against the same quarter a year earlier on the same basis, else the previous quarter;
within +/-5% flat" is the whole rule. Everything here works on `FinancialsRow` values only - no
database, no I/O - so the method can be tested and read on its own.

Revenue's own year-on-year and quarter-on-quarter changes are read **regardless of basis**: a
company that only starts filing consolidated figures once it has a subsidiary still gets a
revenue comparison against last year's standalone number, same as the recovered study's own
`events.csv` does (confirmed against ABB's 2025-12-31 and 2026-03-31 releases, where the "same
basis" profit rule falls back to the previous quarter but revenue is still read against the
standalone release a year before). Only the profit comparison that decides direction requires
the same basis; that is what "on the same basis" in the method qualifies.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from .financials import FinancialsRow

FLAT_BAND_PCT = 5.0

PREVIOUS_QUARTER_MAX_DAYS = 100

SIZE_LARGE = "large >100%"

NOT_SETTLED = "what period this filing's figures cover is not settled"


def _year_ago(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 Feb in a non-leap base year
        return d.replace(year=d.year - 1, day=28)


def pct_change(current: float, base: float) -> float | None:
    """(current - base) / |base| * 100, undefined when the base itself is exactly zero."""
    if base == 0:
        return None
    return (current - base) / abs(base) * 100.0


def size_bucket(abs_pct: float) -> str:
    if abs_pct <= FLAT_BAND_PCT:
        return "flat"
    if abs_pct <= 25.0:
        return "small 5-25%"
    if abs_pct <= 100.0:
        return "medium 25-100%"
    return SIZE_LARGE


def direction_label(pct: float) -> str:
    if abs(pct) <= FLAT_BAND_PCT:
        return "flat"
    return "up" if pct > 0 else "down"


@dataclass(frozen=True)
class QuarterResult:
    """What the method found for one release - or why it could not answer for it."""

    row: FinancialsRow
    status: str  # "ok", or why it was not answered (the keys `compute_company` sets)
    reason: str | None = None
    base_row: FinancialsRow | None = None
    base_kind: str | None = None  # "YoY" or "QoQ"
    base_used: str | None = None  # "YoY vs 2406" - the display label
    previous_row: FinancialsRow | None = None  # the release for the quarter immediately before
    previous_not_a_quarter: bool = False  # there is one, but its figures are not that quarter's
    profit_change_pct: float | None = None
    direction: str | None = None
    size: str | None = None
    loss_flag: str | None = None
    profit_yoy_pct: float | None = None
    profit_qoq_pct: float | None = None
    revenue_yoy_pct: float | None = None
    revenue_qoq_pct: float | None = None
    revenue_agrees: str | None = None
    acceleration: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def _quarter_tag(d: date) -> str:
    return f"{d.year % 100:02d}{d.month:02d}"


def _is_previous_quarter(earlier: date, later: date) -> bool:
    """Whether `earlier` is the quarter immediately before `later`, not one further back."""
    return 0 < (later - earlier).days <= PREVIOUS_QUARTER_MAX_DAYS


def _nearest_before(rows_desc: list[FinancialsRow], period_end: date, *, basis: str | None) -> FinancialsRow | None:
    """The latest usable row strictly before `period_end`, in `rows_desc` (newest first)."""
    for row in rows_desc:
        if row.period_end >= period_end:
            continue
        if basis is not None and row.basis != basis:
            continue
        return row
    return None


def _exact(by_period: dict[date, list[FinancialsRow]], period_end: date, *, basis: str | None) -> FinancialsRow | None:
    for row in by_period.get(period_end, ()):
        if basis is None or row.basis == basis:
            return row
    return None


def _not_a_quarter(row: FinancialsRow, months: int | None) -> QuarterResult:
    if months is None:
        return QuarterResult(
            row, status="period_not_settled", reason=NOT_SETTLED
        )
    length = {6: "half-year", 12: "full-year"}.get(months, f"{months}-month")
    return QuarterResult(row, status="not_a_quarter", reason=f"this filing gives only {length} figures")


def compute_company(
    rows: list[FinancialsRow],
    held_back: dict[tuple[str, str, date], date],
    not_quarters: dict[tuple[str, str, date], int | None],
) -> list[QuarterResult]:
    """Every release of one company, in the order `rows` was given.

    `held_back` names the earlier period of a two-period file (`financials.held_back_periods`), and
    `not_quarters` the releases whose figures are not one quarter's, with the months they cover
    (None: not settled; `run.not_quarters` reads them from the store). Those releases - and any
    release whose own figures are blank - are never used as a base for another quarter, and never
    get a direction of their own.

    Returns one `QuarterResult` per row, **oldest first** - `financials.csv` itself is not sorted,
    and acceleration needs to walk the prior quarter in time.
    """
    rows = sorted(rows, key=lambda r: r.period_end)
    usable = [
        row
        for row in rows
        if row.has_data
        and (row.symbol, row.basis, row.period_end) not in held_back
        and (row.symbol, row.basis, row.period_end) not in not_quarters
    ]
    usable_desc = sorted(usable, key=lambda r: r.period_end, reverse=True)
    usable_by_period: dict[date, list[FinancialsRow]] = {}
    for row in usable:
        usable_by_period.setdefault(row.period_end, []).append(row)

    results: list[QuarterResult] = []

    for row in rows:
        key = (row.symbol, row.basis, row.period_end)
        if not row.has_file:
            results.append(QuarterResult(row, status="no_file", reason="no XBRL file listed for this release"))
            continue
        if key in held_back:
            later = held_back[key]
            results.append(
                QuarterResult(
                    row,
                    status="held_back",
                    reason=f"this file's figures belong to the later period {later.isoformat()}; "
                    "held back per the store's two-period correction rule",
                )
            )
            continue
        if not row.has_data:
            results.append(
                QuarterResult(row, status="no_data", reason="the file lists no profit, revenue or EPS")
            )
            continue
        if key in not_quarters:
            results.append(_not_a_quarter(row, not_quarters[key]))
            continue

        yoy_base = _exact(usable_by_period, _year_ago(row.period_end), basis=row.basis)
        qoq_base = _nearest_before(usable_desc, row.period_end, basis=row.basis)
        before = [
            r
            for r in rows
            if (r.symbol, r.basis, r.period_end) in not_quarters
            and _is_previous_quarter(r.period_end, row.period_end)
        ]
        lost_base = "".join(
            f"; the {r.period_end.isoformat()} filing does not give that quarter's figures alone"
            for r in rows
            if (r.symbol, r.basis, r.period_end) in not_quarters
            and r.basis == row.basis
            and (r in before or r.period_end == _year_ago(row.period_end))
        )
        if yoy_base is not None:
            base, base_kind = yoy_base, "YoY"
        elif qoq_base is None:
            results.append(
                QuarterResult(
                    row,
                    status="no_base",
                    reason=f"no earlier quarter on this basis to compare profit against{lost_base}",
                )
            )
            continue
        elif not _is_previous_quarter(qoq_base.period_end, row.period_end):
            results.append(
                QuarterResult(
                    row,
                    status="no_previous_quarter",
                    reason="no year-ago or previous quarter on this basis to compare profit against; "
                    f"the latest earlier release on this basis is {qoq_base.period_end.isoformat()}{lost_base}",
                )
            )
            continue
        else:
            base, base_kind = qoq_base, "QoQ"

        pct = pct_change(row.profit, base.profit)
        if pct is None:
            results.append(
                QuarterResult(
                    row, status="undefined_base", reason="the base quarter's profit is exactly zero"
                )
            )
            continue

        direction = direction_label(pct)
        size = size_bucket(abs(pct))
        base_used = f"{base_kind} vs {_quarter_tag(base.period_end)}"

        rev_yoy_row = yoy_base or _exact(usable_by_period, _year_ago(row.period_end), basis=None)
        previous = _nearest_before(usable_desc, row.period_end, basis=None)
        if previous is not None and not _is_previous_quarter(previous.period_end, row.period_end):
            previous = None
        rev_qoq_row = (
            _exact(usable_by_period, previous.period_end, basis=row.basis)
            or _exact(usable_by_period, previous.period_end, basis=None)
            if previous
            else None
        )
        revenue_yoy_pct = pct_change(row.revenue, rev_yoy_row.revenue) if rev_yoy_row else None
        revenue_qoq_pct = pct_change(row.revenue, rev_qoq_row.revenue) if rev_qoq_row else None
        profit_yoy_pct = pct_change(row.profit, rev_yoy_row.profit) if rev_yoy_row else None
        profit_qoq_pct = pct_change(row.profit, rev_qoq_row.profit) if rev_qoq_row else None
        losses = [row.profit, base.profit] + ([rev_qoq_row.profit] if rev_qoq_row else [])
        loss_flag = "loss in quarter or base" if any(p < 0 for p in losses) else "profit in both"

        revenue_agrees = _revenue_agrees(direction, pct, revenue_yoy_pct, revenue_qoq_pct)

        result = QuarterResult(
            row,
            status="ok",
            base_row=base,
            base_kind=base_kind,
            base_used=base_used,
            previous_row=rev_qoq_row,
            previous_not_a_quarter=rev_qoq_row is None and bool(before),
            profit_change_pct=pct,
            direction=direction,
            size=size,
            loss_flag=loss_flag,
            profit_yoy_pct=profit_yoy_pct,
            profit_qoq_pct=profit_qoq_pct,
            revenue_yoy_pct=revenue_yoy_pct,
            revenue_qoq_pct=revenue_qoq_pct,
            revenue_agrees=revenue_agrees,
        )
        results.append(result)

    _fill_acceleration(results)
    return results


def _revenue_agrees(
    direction: str, profit_pct: float, revenue_yoy_pct: float | None, revenue_qoq_pct: float | None
) -> str:
    if direction == "flat":
        return "n/a"
    revenue_pct = revenue_yoy_pct if revenue_yoy_pct is not None else revenue_qoq_pct
    if revenue_pct is None:
        return "n/a"
    if abs(revenue_pct) <= FLAT_BAND_PCT:
        return "revenue flat"
    same_sign = (revenue_pct > 0) == (profit_pct > 0)
    return "agrees" if same_sign else "disagrees"


def _fill_acceleration(results: list[QuarterResult]) -> None:
    """Acceleration compares this quarter's own year-on-year profit change against the previous
    quarter's, both read regardless of basis as `profit_yoy` is; "n/a" only where either quarter
    has no year-ago figure, the quarter immediately before has no release, or that quarter was not
    answered (confirmed against ABB's 2025-12-31..2026-06-30 chain, where the QoQ-based quarters
    still read faster or slower, and AADHARHFC's 2024-06-30..2025-03-31 chain, where no year-ago
    release exists)."""
    for i, result in enumerate(results):
        if result.status != "ok":
            continue
        prior = _prior_quarter(results, i)
        if (
            result.profit_yoy_pct is None
            or prior is None
            or prior.status != "ok"
            or prior.profit_yoy_pct is None
        ):
            results[i] = replace(result, acceleration="n/a")
            continue
        if result.profit_yoy_pct > prior.profit_yoy_pct:
            label = "faster than prior quarter"
        elif result.profit_yoy_pct < prior.profit_yoy_pct:
            label = "slower than prior quarter"
        else:
            label = "about the same as prior quarter"
        results[i] = replace(result, acceleration=label)


def _prior_quarter(results: list[QuarterResult], index: int) -> QuarterResult | None:
    """The release for the quarter immediately before this one - on the same basis where it
    exists; None when the latest earlier release is further back than that."""
    current = results[index].row
    earlier = [r for r in results[:index] if r.row.period_end < current.period_end]
    if not earlier:
        return None
    period_end = earlier[-1].row.period_end
    if not _is_previous_quarter(period_end, current.period_end):
        return None
    same_period = [r for r in earlier if r.row.period_end == period_end]
    return next((r for r in same_period if r.row.basis == current.basis), same_period[0])
