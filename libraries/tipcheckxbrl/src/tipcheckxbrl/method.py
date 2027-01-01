"""Step 5 of the recompute: the v4 method for a quarter's quality, its balance sheet and its price.

The study's own scripts (`results-reaction-18-v4/scripts/xq.py`, `bs.py`, `bsval.py`) did not
survive; what did is every number they produced — the fifteen companies' `q4` rows and the 550's
`events.csv`. Each rule below was read back off those numbers and checked against them over the
study's own XBRL files, and the thresholds are the ones the study's bucket labels name
(`b4`: "down >2pp", "up >25% and >=1% of revenue", ">=40%" ...). `README.md` lists where the
recompute and the study still differ, and why.

Every function here is pure: it takes the parsed filings (`instance.Instance`) or, where a filing
could not be read, a `Gap` saying why, and returns measures in the store's status vocabulary. A
figure that is not there says which kind of not-there it is; nothing is read as 0 except a line
the filing itself states as 0.

**The quality of the quarter** (`quality`) compares the quarter with the same quarter a year
earlier, on the same basis:

| Measure | Rule |
|---|---|
| operating margin | (profit before exceptional items and tax + finance costs + depreciation - other income) / revenue |
| other income share | other income / profit before tax, when that profit is positive |
| exceptional share | exceptional items / the absolute profit for the period |
| tax rate change | the tax rate's change in points, when profit before tax is positive in both quarters |
| core profit change | profit before tax less other income and exceptional items, year on year |
| finance cost change | finance costs, year on year; and finance costs as a share of revenue |
| borrowings over six months | borrowings against the balance sheet six months earlier, when both filings carry one; and borrowings as a share of a year's revenue (the quarter's, four times) |
| credit cost change (NBFCs) | impairment on financial instruments as a share of revenue, change in points |

A **sign against the headline** reads against the profit figure: when profit is up, a margin down
by more than 2 points, other income at 40% or more of profit before tax, an exceptional gain of 5%
or more of profit, a tax rate lower by 5 points or more, core profit moving the other way (outside
a ±5% band), finance costs up more than 25% while 1% or more of revenue, borrowings up more than
25% in six months while 10% or more of a year's revenue, an NBFC's credit cost up a point or more
of revenue, or a qualified audit opinion. When profit is down, a margin up by more than 2 points,
an exceptional loss of 5% or more, a tax rate higher by 5 points or more, or core profit moving
the other way. A flat or unjudged headline has no signs. A bank's credit quality is not read: v4
recorded none for any bank, and its rule for banks is not recoverable from what it left.

**The balance sheet** (`balance_sheet`) is read from the latest March or September filing (the
half-years, which carry one), and compared with the same half-year a year earlier: borrowings over
equity (all equity, minority included) and its change, goodwill over total assets, and, from the
year-to-date cash flow statement, operating cash flow over the year's profit (when that profit is
positive) and free cash flow (operating cash flow less purchases of fixed and intangible assets,
each taken as money spent whatever sign it is filed with: v4 took the size of capex).
The receivables gap is receivables' growth less revenue's (year to date) growth, in points. None of
it is read for a bank, an NBFC or an insurer.

**The valuation** (`valuation`) prices the company at the last close before the release, on the
share count from its own shareholding filing (`shares.py`): the market value over the trailing
twelve months' profit (the four quarters' profit for the owners of the parent, else the profit for
the period), over the owners' equity, and the enterprise value (market value + borrowings - cash,
bank balances and current investments) over the trailing twelve months' operating profit before
depreciation. A bank has no P/B or EV/EBITDA, an NBFC no EV/EBITDA, as in v4.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Iterable, Sequence

from tipcheckstore.save import Measure

from .instance import Instance

# The thresholds, as v4's bucket labels name them.
MARGIN_PP = 2.0
OTHER_INCOME_SHARE = 40.0
EXCEPTIONAL_SHARE = 5.0
TAX_PP = 5.0
CORE_BAND = 5.0
FINANCE_COST_YOY = 25.0
FINANCE_COST_SHARE = 1.0
BORROWINGS_6M = 25.0
BORROWINGS_TO_REVENUE = 10.0
CREDIT_COST_PP = 1.0
OWN_HISTORY_MIN = 2

PARAMS = {
    "margin_pp": MARGIN_PP,
    "other_income_share_pct": OTHER_INCOME_SHARE,
    "exceptional_share_pct": EXCEPTIONAL_SHARE,
    "tax_pp": TAX_PP,
    "core_band_pct": CORE_BAND,
    "finance_cost_yoy_pct": FINANCE_COST_YOY,
    "finance_cost_share_pct": FINANCE_COST_SHARE,
    "borrowings_6m_pct": BORROWINGS_6M,
    "borrowings_to_revenue_pct": BORROWINGS_TO_REVENUE,
    "credit_cost_pp": CREDIT_COST_PP,
    "balance_sheet": "latest March or September filing",
    "own_history_min": OWN_HISTORY_MIN,
}
"""Folded into every answer's inputs digest, so changing a threshold is a new answer."""

# Tags, in the order they are tried. The Ind AS template's names first, then the banking one's.
PBT = ("ProfitBeforeTax", "ProfitLossFromOrdinaryActivitiesBeforeTax")
PROFIT = ("ProfitLossForPeriod", "ProfitLossForThePeriod")
OWNERS_PROFIT = ("ProfitOrLossAttributableToOwnersOfParent",)
EXCEPTIONAL = ("ExceptionalItemsBeforeTax", "ExceptionalItems")
REVENUE = ("RevenueFromOperations",)
CREDIT_COST = ("ImpairmentOnFinancialInstruments",)
BORROWINGS = ("BorrowingsNoncurrent", "BorrowingsCurrent")
RECEIVABLES = ("TradeReceivablesCurrent", "TradeReceivablesNoncurrent")
CASH = ("CashAndCashEquivalents", "BankBalanceOtherThanCashAndCashEquivalents", "CurrentInvestments")
CAPEX = (
    "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
)
AUDIT = "DeclarationOfUnmodifiedOpinionOrStatementOnImpactOfAuditQualification"
QUALIFIED = "Statement on impact of audit qualification"

LENDERS = ("banking", "nbfc")
NOT_READ = {
    "banking": "a bank's balance sheet is not read this way",
    "nbfc": "an NBFC's balance sheet is not read this way",
    "insurer": "an insurer's balance sheet is not read this way",
}


@dataclass(frozen=True)
class Gap:
    """A filing the method needed and could not read, and which kind of not-there that is."""

    status: str  # unavailable | not_in_filing | held_back | not_measured
    reason: str


Doc = Instance | Gap | None
"""A filing as the method receives it: read, a gap with its reason, or no such filing at all."""


@dataclass(frozen=True)
class Release:
    """Everything step 5 reads for one release, gathered by the run."""

    period_end: str
    basis: str
    fmt: str  # indas | banking | nbfc | insurer | nonindas
    this: Instance
    year_ago: Doc = None
    six_months_ago: Doc = None
    balance_sheet: Doc = None  # the latest March or September filing (may be `this`)
    balance_sheet_period: str | None = None
    balance_sheet_year_ago: Doc = None
    trailing: Sequence[Doc] = ()  # this quarter and the three before it, newest first


@dataclass(frozen=True)
class Part:
    """A check's measures for one release, and the figures later steps reuse."""

    measures: tuple[Measure, ...]
    signs: tuple[str, ...] = ()
    figures: dict[str, float | None] | None = None


# --- small arithmetic ------------------------------------------------------


def _first(facts: dict[str, float], tags: Iterable[str]) -> float | None:
    for tag in tags:
        if tag in facts:
            return facts[tag]
    return None


def _sum_present(facts: dict[str, float], tags: Iterable[str]) -> float | None:
    """The sum of the tags the filing states, or None when it states none of them."""
    present = [facts[t] for t in tags if t in facts]
    return sum(present) if present else None


def _change(now: float | None, then: float | None) -> float | None:
    """Percent change on the absolute base, as the study computed it; None on a zero base."""
    if now is None or then is None or then == 0:
        return None
    return (now - then) / abs(then) * 100


def _instance(doc: Doc) -> Instance | None:
    return doc if isinstance(doc, Instance) else None


def _missing(doc: Doc, what: str) -> tuple[str, str]:
    """The status and reason for a measure that needed `doc` and could not have it."""
    if isinstance(doc, Gap):
        return doc.status, f"{what}: {doc.reason}"
    return "not_in_filing", f"{what} is not on file"


def _num(name: str, value: float | None, why_not: tuple[str, str] | None = None) -> Measure:
    if value is not None:
        return Measure(name, value=value)
    status, reason = why_not or ("not_in_filing", "the filing does not state it")
    return Measure(name, status=status, reason=reason)


def _na(name: str, reason: str) -> Measure:
    return Measure(name, status="not_applicable", reason=reason)


def operating_margin(q: dict[str, float]) -> float | None:
    revenue, operating = _first(q, REVENUE), ebitda(q)
    if not revenue or operating is None:
        return None
    return operating / revenue * 100


def ebitda(q: dict[str, float]) -> float | None:
    """Operating profit before depreciation, other income and exceptional items."""
    before = q.get("ProfitBeforeExceptionalItemsAndTax")
    if before is None:
        return None
    return (
        before
        + q.get("FinanceCosts", 0.0)
        + q.get("DepreciationDepletionAndAmortisationExpense", 0.0)
        - q.get("OtherIncome", 0.0)
    )


def core_profit(q: dict[str, float]) -> float | None:
    pbt = _first(q, PBT)
    if pbt is None:
        return None
    return pbt - q.get("OtherIncome", 0.0) - (_first(q, EXCEPTIONAL) or 0.0)


def tax_rate(q: dict[str, float]) -> float | None:
    pbt, tax = _first(q, PBT), q.get("TaxExpense")
    if pbt is None or tax is None or pbt <= 0:
        return None
    return tax / pbt * 100


def borrowings(b: dict[str, float]) -> float | None:
    """Borrowings, or None when the balance sheet states no borrowings line at all."""
    return _sum_present(b, BORROWINGS)


def quarter_profit(q: dict[str, float]) -> float | None:
    """The profit the trailing twelve months add up: the owners', else the period's.

    Some filings state the owners' line as 0 where it does not apply; v4 read a 0 there as "not
    stated", and so does this.
    """
    return _first(q, OWNERS_PROFIT) or _first(q, PROFIT)


def credit_cost(q: dict[str, float]) -> float | None:
    cost, revenue = _first(q, CREDIT_COST), _first(q, REVENUE)
    if cost is None or not revenue:
        return None
    return cost / revenue * 100


# --- the quality of the quarter --------------------------------------------


def quality(release: Release, direction: str | None) -> Part:
    """The quality measures and the signs against the headline.

    `direction` is step 1's headline (up, down, flat, or None when step 1 did not judge it).
    """
    q = release.this.quarter
    year = _instance(release.year_ago)
    yq = year.quarter if year else {}
    no_year = _missing(release.year_ago, "the same quarter a year earlier")
    figures: dict[str, float | None] = {}
    measures: list[Measure] = []
    insurer = release.fmt == "insurer"
    lender = release.fmt in LENDERS

    if insurer:
        for name in ("margin", "margin_change", "other_income_share", "exceptional_share",
                     "tax_change", "core_profit_yoy", "finance_cost_yoy", "finance_cost_share",
                     "borrowings_6m", "borrowings_to_revenue"):
            measures.append(_na(name, "an insurer's results are not read this way"))
    else:
        if lender:
            for name in ("margin", "margin_change", "finance_cost_yoy", "finance_cost_share",
                         "borrowings_6m", "borrowings_to_revenue"):
                measures.append(_na(name, "a lender's margin, finance cost and borrowings are its business"))
        else:
            margin = operating_margin(q)
            figures["margin"] = margin
            measures.append(_num("margin", margin))
            if margin is None:
                measures.append(_num("margin_change", None))
            elif year is None:
                measures.append(_num("margin_change", None, no_year))
            else:
                then = operating_margin(yq)
                figures["margin_change"] = None if then is None else margin - then
                measures.append(_num("margin_change", figures["margin_change"],
                                     None if then is not None else ("not_in_filing", "the year-earlier filing does not state the margin")))

        pbt = _first(q, PBT)
        if pbt is not None and pbt > 0:
            figures["other_income_share"] = q.get("OtherIncome", 0.0) / pbt * 100
            measures.append(_num("other_income_share", figures["other_income_share"]))
        elif pbt is None:
            measures.append(_num("other_income_share", None))
        else:
            measures.append(_na("other_income_share", "profit before tax is not positive"))

        profit = _first(q, PROFIT)
        if profit:
            figures["exceptional_share"] = (_first(q, EXCEPTIONAL) or 0.0) / abs(profit) * 100
            measures.append(_num("exceptional_share", figures["exceptional_share"]))
        else:
            measures.append(_num("exceptional_share", None))

        now_rate, then_rate = tax_rate(q), tax_rate(yq)
        if year is None:
            measures.append(_num("tax_change", None, no_year))
        elif now_rate is None or then_rate is None:
            measures.append(_na("tax_change", "profit before tax is not positive in both quarters, or the tax line is missing"))
        else:
            figures["tax_change"] = now_rate - then_rate
            measures.append(_num("tax_change", figures["tax_change"]))

        if year is None:
            measures.append(_num("core_profit_yoy", None, no_year))
        else:
            figures["core_profit_yoy"] = _change(core_profit(q), core_profit(yq))
            measures.append(_num("core_profit_yoy", figures["core_profit_yoy"],
                                 ("not_measured", "core profit a year earlier is zero or not stated")))

        if not lender:
            revenue = _first(q, REVENUE)
            if year is None:
                measures.append(_num("finance_cost_yoy", None, no_year))
            else:
                figures["finance_cost_yoy"] = _change(q.get("FinanceCosts"), yq.get("FinanceCosts"))
                measures.append(_num("finance_cost_yoy", figures["finance_cost_yoy"],
                                     ("not_measured", "finance costs a year earlier are zero or not stated")))
            fc = q.get("FinanceCosts")
            figures["finance_cost_share"] = fc / revenue * 100 if fc is not None and revenue else None
            measures.append(_num("finance_cost_share", figures["finance_cost_share"]))

            six = _instance(release.six_months_ago)
            debt = borrowings(release.this.balance) if release.this.has_balance_sheet else None
            if not release.this.has_balance_sheet:
                measures.append(_na("borrowings_6m", "this quarter's filing carries no balance sheet"))
            elif six is None or not six.has_balance_sheet:
                measures.append(_num("borrowings_6m", None, _missing(release.six_months_ago, "the balance sheet six months earlier")
                                     if six is None else ("not_in_filing", "the filing six months earlier carries no balance sheet")))
            else:
                figures["borrowings_6m"] = _change(debt, borrowings(six.balance))
                measures.append(_num("borrowings_6m", figures["borrowings_6m"],
                                     ("not_measured", "borrowings six months earlier are zero or not stated")))
            figures["borrowings_to_revenue"] = (
                debt / (4 * revenue) * 100 if debt is not None and revenue else None
            )
            measures.append(_num("borrowings_to_revenue", figures["borrowings_to_revenue"],
                                 ("not_applicable", "this quarter's filing carries no balance sheet")
                                 if not release.this.has_balance_sheet else None))

    if release.fmt == "nbfc":
        now_cost = credit_cost(q)
        then_cost = credit_cost(yq) if year else None
        figures["credit_cost_change"] = (
            now_cost - then_cost if now_cost is not None and then_cost is not None else None
        )
        measures.append(_num("credit_cost_change", figures["credit_cost_change"],
                             no_year if year is None else None))
    elif release.fmt == "banking":
        measures.append(Measure("credit_cost_change", status="not_computed",
                                reason="v4 recorded no credit-quality reading for a bank, and its bank rule is not recoverable"))

    audit = release.this.words.get(AUDIT)
    measures.append(Measure("audit", text=audit) if audit else
                    Measure("audit", status="not_in_filing", reason="the filing states no audit opinion"))

    signs = _signs(figures, direction, audit)
    if direction in ("up", "down"):
        measures.append(Measure("signs_against", value=float(len(signs))))
        measures.append(Measure("signs_list", text="; ".join(signs)) if signs else
                        Measure("signs_list", text="none"))
    else:
        why = "step 1 did not judge the headline" if direction is None else f"the headline is {direction}"
        measures.append(_na("signs_against", f"{why}, so nothing reads against it"))
        measures.append(_na("signs_list", f"{why}, so nothing reads against it"))
    return Part(tuple(measures), tuple(signs), figures)


def _signs(f: dict[str, float | None], direction: str | None, audit: str | None) -> list[str]:
    """The signs against the headline, in v4's order."""
    def above(name: str, limit: float) -> bool:
        value = f.get(name)
        return value is not None and value > limit

    def at_least(name: str, limit: float) -> bool:
        value = f.get(name)
        return value is not None and value >= limit

    def at_most(name: str, limit: float) -> bool:
        value = f.get(name)
        return value is not None and value <= limit

    def below(name: str, limit: float) -> bool:
        value = f.get(name)
        return value is not None and value < limit

    core = f.get("core_profit_yoy")
    core_way = None if core is None else ("up" if core > CORE_BAND else "down" if core < -CORE_BAND else "flat")
    signs: list[str] = []
    if direction == "up":
        if below("margin_change", -MARGIN_PP):
            signs.append("margin down")
        if at_least("other_income_share", OTHER_INCOME_SHARE):
            signs.append("other income >=40% of PBT")
        if at_least("exceptional_share", EXCEPTIONAL_SHARE):
            signs.append("exceptional gain")
        if at_most("tax_change", -TAX_PP):
            signs.append("tax rate lower")
        if core_way == "down":
            signs.append("core profit against headline")
        if above("finance_cost_yoy", FINANCE_COST_YOY) and at_least("finance_cost_share", FINANCE_COST_SHARE):
            signs.append("finance cost up")
        if above("borrowings_6m", BORROWINGS_6M) and at_least("borrowings_to_revenue", BORROWINGS_TO_REVENUE):
            signs.append("borrowings up")
        if at_least("credit_cost_change", CREDIT_COST_PP):
            signs.append("credit quality worse")
        if audit == QUALIFIED:
            signs.append("audit qualification")
    elif direction == "down":
        if above("margin_change", MARGIN_PP):
            signs.append("margin up")
        if at_most("exceptional_share", -EXCEPTIONAL_SHARE):
            signs.append("exceptional loss")
        if at_least("tax_change", TAX_PP):
            signs.append("tax rate higher")
        if core_way == "up":
            signs.append("core profit against headline")
    return signs


# --- the balance sheet -----------------------------------------------------


def balance_sheet(release: Release) -> Part:
    names = ("de", "de_change", "goodwill_share", "ocf_vs_pat", "fcf", "fcf_positive", "receivables_gap")
    if release.fmt in NOT_READ:
        return Part(tuple(_na(n, NOT_READ[release.fmt]) for n in ("balance_sheet_quarter", *names)))
    doc = release.balance_sheet
    bs = _instance(doc)
    if bs is None or not bs.has_balance_sheet:
        why = (_missing(doc, f"the {release.balance_sheet_period} balance sheet") if bs is None else
               ("not_in_filing", f"the {release.balance_sheet_period} filing carries no balance sheet"))
        return Part(tuple(Measure(n, status=why[0], reason=why[1]) for n in ("balance_sheet_quarter", *names)))

    b, ytd = bs.balance, bs.ytd
    measures = [Measure("balance_sheet_quarter", text=release.balance_sheet_period)]
    year = _instance(release.balance_sheet_year_ago)
    yb = year.balance if year and year.has_balance_sheet else None
    no_year = (_missing(release.balance_sheet_year_ago, "the balance sheet a year earlier") if year is None else
               ("not_in_filing", "the filing a year earlier carries no balance sheet"))

    equity, debt = b.get("Equity"), borrowings(b)
    de = debt / equity if debt is not None and equity and equity > 0 else None
    measures.append(_num("de", de, ("not_applicable", "equity is not positive") if equity is not None and equity <= 0
                         else ("not_in_filing", "the balance sheet states no borrowings line")))
    if de is None:
        measures.append(_num("de_change", None, ("not_measured", "there is no borrowings-over-equity to compare")))
    elif yb is None:
        measures.append(_num("de_change", None, no_year))
    else:
        then_equity, then_debt = yb.get("Equity"), borrowings(yb)
        then = then_debt / then_equity if then_debt is not None and then_equity and then_equity > 0 else None
        measures.append(_num("de_change", None if then is None else de - then,
                             ("not_in_filing", "the year-earlier balance sheet states no borrowings, or equity is not positive")))

    # A full balance sheet with no goodwill line has no goodwill, as v4 read it.
    assets = b.get("Assets")
    measures.append(_num("goodwill_share", b.get("Goodwill", 0.0) / assets * 100 if assets else None))

    ocf = ytd.get("CashFlowsFromUsedInOperatingActivities")
    profit = _first(ytd, PROFIT)
    if ocf is None:
        why = ("not_in_filing", "the cash flow statement is not tagged for the year to date")
        measures += [Measure(n, status=why[0], reason=why[1]) for n in ("ocf_vs_pat", "fcf", "fcf_positive")]
    else:
        if profit is not None and profit > 0:
            measures.append(Measure("ocf_vs_pat", value=ocf / profit * 100))
        else:
            measures.append(_na("ocf_vs_pat", "a loss, or no profit, for the year to date"))
        fcf = ocf - sum(abs(ytd.get(t, 0.0)) for t in CAPEX)  # some filings tag the purchases negative
        measures.append(Measure("fcf", value=fcf))
        measures.append(Measure("fcf_positive", text="yes" if fcf > 0 else "no"))

    receivables = _sum_present(b, RECEIVABLES)
    revenue = _first(ytd, REVENUE)
    then_receivables = _sum_present(yb, RECEIVABLES) if yb is not None else None
    then_revenue = _first(year.ytd, REVENUE) if year else None
    if yb is None:
        measures.append(_num("receivables_gap", None, no_year))
    else:
        grew = _change(receivables, then_receivables) if then_receivables else None
        sold = _change(revenue, then_revenue)
        measures.append(_num("receivables_gap", None if grew is None or sold is None else grew - sold,
                             ("not_in_filing", "receivables or year-to-date revenue are missing in one of the two years")))
    return Part(tuple(measures))


# --- the valuation ---------------------------------------------------------


@dataclass(frozen=True)
class Price:
    """The close a valuation is struck on, as the price layer hands it over.

    `adjusted_to` is the date through which the vendor has adjusted the close for splits and
    bonuses (Upstox adjusts its whole history at every pull), or None for a close as traded.
    An adjusted close is paired with the share count carried to that same date (`shares.py`).
    """

    session_date: str
    close: float
    series_id: int | None = None
    adjusted_to: str | None = None


@dataclass(frozen=True)
class ShareCount:
    shares: float
    source: str  # in words: the shareholding filing and any split or bonus applied
    filing_id: int | None = None


def trailing(docs: Sequence[Doc], read) -> tuple[float | None, tuple[str, str] | None]:
    """Four quarters of `read(quarter facts)` added up, or why not."""
    if len(docs) < 4:
        return None, ("not_in_filing", "fewer than four quarters on file")
    total = 0.0
    for doc in docs[:4]:
        inst = _instance(doc)
        if inst is None:
            return None, _missing(doc, "a quarter of the trailing twelve months")
        value = read(inst.quarter) if inst.quarter else None
        if value is None:
            return None, ("not_in_filing", f"the {inst.period_end} filing states no quarter figure")
        total += value
    return total, None


def valuation(release: Release, price: Price, shares: ShareCount) -> Part:
    """P/E, P/B and EV/EBITDA at `price` on `shares`. P/E against its own history is added by the run."""
    market_value = shares.shares * price.close
    measures = [
        Measure("price", value=price.close),
        Measure("price_date", text=price.session_date),
        Measure("shares", value=shares.shares),
        Measure("shares_source", text=shares.source),
        Measure("market_value", value=market_value),
    ]
    figures: dict[str, float | None] = {"market_value": market_value}

    if release.fmt == "insurer":
        measures.append(_na("ttm_profit", "an insurer's results are not read this way"))
        measures.append(_na("pe", "an insurer's results are not read this way"))
    else:
        ttm, why = trailing(release.trailing, quarter_profit)
        figures["ttm_profit"] = ttm
        measures.append(_num("ttm_profit", ttm, why))
        if ttm is None:
            measures.append(_num("pe", None, why))
        elif ttm <= 0:
            measures.append(_na("pe", "a loss over the trailing twelve months"))
        else:
            figures["pe"] = market_value / ttm
            measures.append(Measure("pe", value=figures["pe"]))

    bs = _instance(release.balance_sheet)
    b = bs.balance if bs and bs.has_balance_sheet else None
    no_bs = (_missing(release.balance_sheet, f"the {release.balance_sheet_period} balance sheet") if bs is None
             else ("not_in_filing", f"the {release.balance_sheet_period} filing carries no balance sheet"))
    if release.fmt in ("banking", "insurer"):
        measures.append(_na("book_value", "v4 gives a bank or an insurer no P/B"))
        measures.append(_na("pb", "v4 gives a bank or an insurer no P/B"))
    elif b is None:
        measures.append(_num("book_value", None, no_bs))
        measures.append(_num("pb", None, no_bs))
    else:
        book = _first(b, ("EquityAttributableToOwnersOfParent", "Equity"))
        measures.append(_num("book_value", book))
        if book is not None and book > 0:
            measures.append(Measure("pb", value=market_value / book))
        else:
            measures.append(_num("pb", None, ("not_applicable", "equity is not positive") if book is not None else None))

    if release.fmt in ("banking", "nbfc", "insurer"):
        for name in ("net_debt", "ebitda_ttm", "ev_ebitda"):
            measures.append(_na(name, "EV/EBITDA does not apply to a lender or an insurer"))
    else:
        ebitda_ttm, why = trailing(release.trailing, ebitda)
        # A full balance sheet with no borrowings line has no borrowings: v4 valued it so, though
        # it gives such a company no borrowings-over-equity (there is no line to divide).
        net_debt = None if b is None else (borrowings(b) or 0.0) - (_sum_present(b, CASH) or 0.0)
        measures.append(_num("net_debt", net_debt, no_bs))
        measures.append(_num("ebitda_ttm", ebitda_ttm, why))
        if ebitda_ttm is None or net_debt is None:
            measures.append(_num("ev_ebitda", None, why if ebitda_ttm is None else no_bs))
        elif ebitda_ttm <= 0:
            measures.append(_na("ev_ebitda", "operating profit before depreciation is not positive over the year"))
        else:
            measures.append(Measure("ev_ebitda", value=(market_value + net_debt) / ebitda_ttm))
    measures.append(Measure("pe_vs_sector", status="not_computed",
                            reason="needs every company in the sector priced for the same quarter; the sector pass comes with the price layer"))
    return Part(tuple(measures), figures=figures)


def against_own_history(pe: float | None, earlier: Sequence[float]) -> Measure:
    """P/E over the median of the company's own earlier positive P/Es (v4 needs two)."""
    if pe is None:
        return _na("pe_vs_own_median", "no positive P/E for this release")
    history = [p for p in earlier if p is not None and p > 0]
    if len(history) < OWN_HISTORY_MIN:
        return Measure("pe_vs_own_median", status="not_measured",
                       reason=f"fewer than {OWN_HISTORY_MIN} earlier P/Es")
    return Measure("pe_vs_own_median", value=pe / statistics.median(history))
