"""The v4 method, checked against the numbers v4 itself recorded.

NAZARA's July-September 2025 release is the reference: its `q4` row in
`results-reaction-18-v4-forward/inputs/rows4_15.json` (the seed's fixture has it) and its
`events.csv` row give every quality and balance-sheet figure, and its valuation is the share-count
defect the store was designed around — 29.0 on the 79.9M shares v4 implied from profit over EPS,
134.4 on the 370.5M its shareholding filing reports.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from xbrltest import AUBANK, FIXTURES, NAZARA, locator
from xbrltest import no_network  # noqa: F401  (pytest fixtures)
from tipcheckxbrl import method
from tipcheckxbrl.instance import Instance, read_instance
from tipcheckxbrl.method import Gap, Price, Release, ShareCount


def _read(company_id: int, name: str, period_end: str) -> Instance:
    return read_instance(FIXTURES / locator(company_id, name), period_end)


@pytest.fixture(scope="module")
def nazara_2509() -> Release:
    sep25 = _read(NAZARA, "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml", "2025-09-30")
    jun25 = _read(NAZARA, "INTEGRATED_FILING_INDAS_1510585_12082025093306_WEB.xml", "2025-06-30")
    mar25 = _read(NAZARA, "INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml", "2025-03-31")
    dec24 = _read(NAZARA, "INDAS_120560_1384089_14022025035830.xml", "2024-12-31")
    sep24 = _read(NAZARA, "INDAS_116761_1315191_15112024045205.xml", "2024-09-30")
    return Release(
        period_end="2025-09-30", basis="C", fmt="indas", this=sep25,
        year_ago=sep24, six_months_ago=mar25,
        balance_sheet=sep25, balance_sheet_period="2025-09-30", balance_sheet_year_ago=sep24,
        trailing=[sep25, jun25, mar25, dec24],
    )


def _values(part: method.Part) -> dict[str, float | str | None]:
    return {m.name: (m.value if m.value is not None else m.text) for m in part.measures}


def _statuses(part: method.Part) -> dict[str, str]:
    return {m.name: m.status for m in part.measures}


def test_quality_matches_v4(nazara_2509):
    part = method.quality(nazara_2509, "down")
    v = _values(part)
    # v4's q4 row for NAZARA 2509, to the digits it printed
    assert v["margin"] == pytest.approx(11.35888766477985)
    assert v["margin_change"] == pytest.approx(3.4702565742926117)
    assert v["other_income_share"] == pytest.approx(606.9461999230642)
    assert v["exceptional_share"] == pytest.approx(-2695.844385499558)
    assert v["tax_change"] == pytest.approx(-20.158806865370984)
    assert v["core_profit_yoy"] == pytest.approx(-234.33476394849782)
    assert v["finance_cost_yoy"] == pytest.approx(286.8571428571429)
    assert v["finance_cost_share"] == pytest.approx(1.2859476503438059)
    assert v["borrowings_6m"] == pytest.approx(-39.93770793515962)
    assert v["borrowings_to_revenue"] == pytest.approx(4.029270979751548)
    assert v["audit"] == "Not applicable"
    # profit down: a margin up and an exceptional loss read against it, as v4 listed them
    assert part.signs == ("margin up", "exceptional loss")
    assert v["signs_against"] == 2.0
    assert v["signs_list"] == "margin up; exceptional loss"


def test_with_no_headline_direction_nothing_reads_against_it(nazara_2509):
    part = method.quality(nazara_2509, "flat")
    assert part.signs == ()
    assert _statuses(part)["signs_against"] == "not_applicable"
    assert _statuses(method.quality(nazara_2509, None))["signs_list"] == "not_applicable"


def test_balance_sheet_matches_v4(nazara_2509):
    v = _values(method.balance_sheet(nazara_2509))
    assert v["balance_sheet_quarter"] == "2025-09-30"
    assert v["de"] == pytest.approx(0.02443815289614433)
    assert v["de_change"] == pytest.approx(0.0015356188683969436)
    assert v["goodwill_share"] == pytest.approx(15.049123754299062)
    assert v["ocf_vs_pat"] == pytest.approx(220.27570361861)
    assert v["fcf"] == pytest.approx(-167800000.0)
    assert v["fcf_positive"] == "no"


@pytest.mark.parametrize("ppe, intangibles", [(60.0, 30.0), (-60.0, -30.0), (60.0, -30.0)])
def test_capex_is_taken_off_operating_cash_flow_whichever_sign_it_is_filed_with(ppe, intangibles):
    # Some filings tag the purchases of fixed and intangible assets as negative outflows; v4 took the
    # size of capex (results-reaction-18-v4/scripts/bsval.py: fcf = ocf - abs(capex)). Here each
    # purchase counts as spent, whatever its sign.
    ytd = {"CashFlowsFromUsedInOperatingActivities": 100.0, "ProfitLossForPeriod": 50.0,
           "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": ppe,
           "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities": intangibles}
    sep = Instance("2026-09-30", ytd=ytd, balance={"Equity": 1000.0, "Assets": 2000.0})
    release = Release(period_end="2026-09-30", basis="C", fmt="indas", this=sep,
                      balance_sheet=sep, balance_sheet_period="2026-09-30")
    v = _values(method.balance_sheet(release))
    assert v["fcf"] == pytest.approx(10.0)
    assert v["fcf_positive"] == "yes"


def test_a_year_earlier_without_year_to_date_figures_leaves_the_receivables_gap_unread(nazara_2509):
    part = method.balance_sheet(nazara_2509)
    gap = next(m for m in part.measures if m.name == "receivables_gap")
    assert gap.status == "not_in_filing" and gap.value is None


def test_valuation_on_the_shareholding_count_corrects_the_eps_implied_one(nazara_2509):
    price = Price("2025-11-11", 256.4, series_id=None)  # v4's close for this release
    filed = ShareCount(370465024.0, "shareholding filing as of 2025-09-30")
    part = method.valuation(nazara_2509, price, filed)
    v = _values(part)
    assert v["ttm_profit"] == pytest.approx(706500000.0)          # v4's ttm, to the rupee
    assert v["market_value"] == pytest.approx(370465024.0 * 256.4)
    assert v["pe"] == pytest.approx(134.45, abs=0.01)              # 29.0 on v4's EPS-implied count
    assert v["pb"] == pytest.approx(2.80, abs=0.01)                # 0.60 on v4's count
    # On v4's own count the same code gives v4's own figures back.
    eps_implied = method.valuation(nazara_2509, price, ShareCount(79895833.33333334, "EPS-implied"))
    w = _values(eps_implied)
    assert w["pe"] == pytest.approx(28.99545883463081)
    assert w["pb"] == pytest.approx(0.6034048120492693)
    assert w["ev_ebitda"] == pytest.approx(7.750596336259108)
    assert _statuses(part)["pe_vs_sector"] == "not_computed"


def test_a_loss_over_the_year_has_no_pe(nazara_2509):
    loss = replace(nazara_2509, trailing=[Instance("2025-09-30", quarter={"ProfitLossForPeriod": -10.0})] * 4)
    part = method.valuation(loss, Price("2025-11-11", 256.4), ShareCount(1e8, "x"))
    pe = next(m for m in part.measures if m.name == "pe")
    assert (pe.status, pe.reason) == ("not_applicable", "a loss over the trailing twelve months")


def test_a_missing_quarter_says_why_the_trailing_figures_are_not_there(nazara_2509):
    gap = Gap("unavailable", "the XBRL file has not been fetched yet")
    part = method.valuation(replace(nazara_2509, trailing=[*nazara_2509.trailing[:3], gap]),
                            Price("2025-11-11", 256.4), ShareCount(1e8, "x"))
    pe = next(m for m in part.measures if m.name == "pe")
    assert pe.status == "unavailable"
    assert "not been fetched" in pe.reason


def test_p_e_against_its_own_history_needs_two_earlier_p_es():
    assert method.against_own_history(50.0, [40.0]).status == "not_measured"
    assert method.against_own_history(50.0, [40.0, 60.0, -3.0]).value == pytest.approx(1.0)
    assert method.against_own_history(None, [40.0, 60.0]).status == "not_applicable"


# --- a bank ---------------------------------------------------------------


@pytest.fixture(scope="module")
def aubank_2509() -> Release:
    sep25 = _read(AUBANK, "INTEGRATED_FILING_BANKING_1552947_17102025092000_WEB.xml", "2025-09-30")
    sep24 = _read(AUBANK, "BANKING_113156_1286654_24102024102816.xml", "2024-09-30")
    return Release(period_end="2025-09-30", basis="S", fmt="banking", this=sep25, year_ago=sep24,
                   balance_sheet=sep25, balance_sheet_period="2025-09-30")


def test_a_bank_reads_on_its_own_template_and_matches_v4(aubank_2509):
    part = method.quality(aubank_2509, "flat")
    v, s = _values(part), _statuses(part)
    # events.csv, AUBANK 2509 S: oi 97.7625, exc 0, tax_pp -1.6684, core -86.5013
    assert v["other_income_share"] == pytest.approx(97.7625, abs=1e-4)
    assert v["exceptional_share"] == pytest.approx(0.0)
    assert v["tax_change"] == pytest.approx(-1.6684, abs=1e-4)
    assert v["core_profit_yoy"] == pytest.approx(-86.5013, abs=1e-4)
    assert s["margin"] == "not_applicable"
    assert s["credit_cost_change"] == "not_computed"


def test_a_banks_balance_sheet_is_not_read_and_it_has_no_p_b(aubank_2509):
    assert set(_statuses(method.balance_sheet(aubank_2509)).values()) == {"not_applicable"}
    part = method.valuation(aubank_2509, Price("2025-10-16", 700.0), ShareCount(746111222.0, "x"))
    s = _statuses(part)
    assert s["pb"] == s["ev_ebitda"] == "not_applicable"


# --- the signs, one at a time ----------------------------------------------


def _quarter(**facts: float) -> dict[str, float]:
    base = {
        "RevenueFromOperations": 1000.0, "OtherIncome": 10.0, "FinanceCosts": 5.0,
        "DepreciationDepletionAndAmortisationExpense": 20.0, "ProfitBeforeExceptionalItemsAndTax": 100.0,
        "ExceptionalItemsBeforeTax": 0.0, "ProfitBeforeTax": 100.0, "TaxExpense": 25.0,
        "ProfitLossForPeriod": 75.0,
    }
    base.update(facts)
    return base


def _release(now: dict, then: dict, fmt: str = "indas", audit: str = "Declaration of unmodified opinion",
             balance: dict | None = None, six: dict | None = None) -> Release:
    words = {method.AUDIT: audit}
    return Release(
        period_end="2026-09-30", basis="C", fmt=fmt,
        this=Instance("2026-09-30", quarter=now, balance=balance or {}, words=words),
        year_ago=Instance("2025-09-30", quarter=then),
        six_months_ago=Instance("2026-03-31", balance=six or {}),
    )


def test_profit_up_with_each_sign_against_it():
    now = _quarter(ProfitBeforeExceptionalItemsAndTax=60.0, OtherIncome=40.0, ExceptionalItemsBeforeTax=40.0,
                   ProfitBeforeTax=100.0, TaxExpense=10.0, FinanceCosts=20.0)
    then = _quarter(FinanceCosts=10.0)
    balance = {"Equity": 1.0, "BorrowingsCurrent": 500.0}
    six = {"Equity": 1.0, "BorrowingsCurrent": 100.0}
    part = method.quality(_release(now, then, audit=method.QUALIFIED, balance=balance, six=six), "up")
    assert part.signs == (
        "margin down", "other income >=40% of PBT", "exceptional gain", "tax rate lower",
        "core profit against headline", "finance cost up", "borrowings up", "audit qualification",
    )


def test_the_thresholds_are_v4s_edges():
    then = _quarter()  # an operating margin of 11.5%
    # a margin down 1.9 points is "within ±2pp"; down 2.1 is a sign; other income at exactly 40% is one
    near = method.quality(_release(_quarter(ProfitBeforeExceptionalItemsAndTax=111.0, OtherIncome=40.0), then), "up")
    assert near.figures["margin_change"] == pytest.approx(-1.9)
    assert "margin down" not in near.signs
    assert "other income >=40% of PBT" in near.signs
    over = method.quality(_release(_quarter(ProfitBeforeExceptionalItemsAndTax=109.0, OtherIncome=40.0), then), "up")
    assert "margin down" in over.signs
    # finance costs up 26% but under 1% of revenue: not a sign
    part = method.quality(_release(_quarter(FinanceCosts=6.3), then), "up")
    assert part.figures["finance_cost_yoy"] > 25 and "finance cost up" not in part.signs


def test_profit_down_with_each_sign_against_it():
    now = _quarter(ProfitBeforeExceptionalItemsAndTax=200.0, ExceptionalItemsBeforeTax=-150.0,
                   ProfitBeforeTax=50.0, TaxExpense=20.0, ProfitLossForPeriod=30.0)
    part = method.quality(_release(now, _quarter()), "down")
    assert part.signs == ("margin up", "exceptional loss", "tax rate higher", "core profit against headline")


def test_an_nbfc_reads_its_credit_cost_and_skips_margin_and_borrowings():
    now = _quarter(ImpairmentOnFinancialInstruments=30.0)
    then = _quarter(ImpairmentOnFinancialInstruments=15.0)
    part = method.quality(_release(now, then, fmt="nbfc"), "up")
    assert part.figures["credit_cost_change"] == pytest.approx(1.5)
    assert "credit quality worse" in part.signs
    assert _statuses(part)["margin"] == "not_applicable"
    assert _statuses(method.balance_sheet(_release(now, then, fmt="nbfc")))["de"] == "not_applicable"


def test_an_insurer_is_not_read_this_way():
    part = method.quality(_release(_quarter(), _quarter(), fmt="insurer"), "up")
    assert _statuses(part)["other_income_share"] == "not_applicable"


def test_a_missing_year_earlier_filing_says_so():
    release = Release(period_end="2026-09-30", basis="C", fmt="indas",
                      this=Instance("2026-09-30", quarter=_quarter()),
                      year_ago=Gap("unavailable", "the XBRL file has not been fetched yet"))
    tax = next(m for m in method.quality(release, "up").measures if m.name == "tax_change")
    assert tax.status == "unavailable"
    assert tax.reason == "the same quarter a year earlier: the XBRL file has not been fetched yet"
    none = Release(period_end="2026-09-30", basis="C", fmt="indas", this=Instance("2026-09-30", quarter=_quarter()))
    core = next(m for m in method.quality(none, "up").measures if m.name == "core_profit_yoy")
    assert (core.status, core.reason) == ("not_in_filing", "the same quarter a year earlier is not on file")
