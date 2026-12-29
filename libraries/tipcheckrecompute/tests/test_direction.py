"""Checked against `financials.csv` and `events.csv` of the recovered study files by hand before
being written as tests: AADHARHFC's whole chain, and one release each of 63MOONS and ABB, so the
numbers below are not invented - they are what the recovered data and the recompute method, read
together, actually give.
"""

from __future__ import annotations

from datetime import date

import pytest
from recomputetest import row

from tipcheckrecompute.answers import build_answer
from tipcheckrecompute.direction import compute_company, direction_label, pct_change, size_bucket


def test_pct_change_against_a_negative_base():
    # 63MOONS 2026-06-30 vs 2025-06-30: profit -475598000 against a base of -26015000.
    pct = pct_change(-475598000.0, -26015000.0)
    assert pct == pytest.approx(-1728.1684, abs=0.01)


def test_pct_change_undefined_when_base_is_zero():
    assert pct_change(5.0, 0.0) is None


@pytest.mark.parametrize(
    "pct,expected",
    [(0.0, "flat"), (5.0, "flat"), (-5.0, "flat"), (5.01, "up"), (-5.01, "down"), (100.0, "up")],
)
def test_direction_label_band(pct, expected):
    assert direction_label(pct) == expected


@pytest.mark.parametrize(
    "abs_pct,expected",
    [(0.0, "flat"), (5.0, "flat"), (5.01, "small 5-25%"), (25.0, "small 5-25%"),
     (25.01, "medium 25-100%"), (100.0, "medium 25-100%"), (100.01, "large >100%")],
)
def test_size_bucket(abs_pct, expected):
    assert size_bucket(abs_pct) == expected


def test_aadharhfc_chain_yoy_qoq_fallback_and_acceleration():
    rows = [
        row("AADHARHFC", "2024-03-31", profit=2017600000.0, revenue=6917900000.0),
        row("AADHARHFC", "2024-06-30", profit=2001400000.0, revenue=7131400000.0),
        row("AADHARHFC", "2024-09-30", profit=2275100000.0, revenue=7642700000.0),
        row("AADHARHFC", "2024-12-31", profit=2393400000.0, revenue=7976100000.0),
        row("AADHARHFC", "2025-03-31", profit=2448400000.0, revenue=8326100000.0),
        row("AADHARHFC", "2025-06-30", profit=2372800000.0, revenue=8481800000.0),
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}

    # The first-ever quarter has nothing to compare against at all.
    first = results["2024-03-31"]
    assert first.status == "no_base"

    # 2024-06-30: no 2023-06-30 row exists, so it falls back to the previous quarter.
    jun = results["2024-06-30"]
    assert jun.base_kind == "QoQ"
    assert jun.direction == "flat"  # -0.80%, inside the band
    assert jun.acceleration == "n/a"  # no year-ago release, so no year-on-year growth to compare

    # 2024-12-31: still no year-ago row (2023-12-31 absent), QoQ vs 2024-09-30.
    dec = results["2024-12-31"]
    assert dec.base_kind == "QoQ"
    assert dec.profit_change_pct == pytest.approx(5.1998, abs=0.01)
    assert dec.direction == "up"  # 5.1998% is just outside the +/-5% flat band
    assert dec.acceleration == "n/a"
    assert dec.loss_flag == "profit in both"

    # 2025-03-31: 2024-03-31 now exists, so YoY is used - but the prior quarter (Dec) has no
    # year-ago release of its own, so there is nothing to compare against.
    mar = results["2025-03-31"]
    assert mar.base_kind == "YoY"
    assert mar.profit_change_pct == pytest.approx(21.3521, abs=0.01)
    assert mar.acceleration == "n/a"

    # 2025-06-30: both this and the prior quarter (Mar) have a year-on-year change to compare.
    jun25 = results["2025-06-30"]
    assert jun25.base_kind == "YoY"
    assert jun25.profit_change_pct == pytest.approx(18.5570, abs=0.01)
    assert jun25.acceleration == "slower than prior quarter"  # 18.56 < 21.35


def test_63moons_yoy_loss_in_base_and_large_bucket():
    rows = [
        row("63MOONS", "2025-06-30", profit=-26015000.0, revenue=304485000.0),
        row("63MOONS", "2026-06-30", profit=-475598000.0, revenue=1371655000.0),
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    jun26 = results["2026-06-30"]
    assert jun26.base_kind == "YoY"
    assert jun26.profit_change_pct == pytest.approx(-1728.1684, abs=0.01)
    assert jun26.direction == "down"
    assert jun26.size == "large >100%"
    assert jun26.loss_flag == "loss in quarter or base"
    assert jun26.revenue_yoy_pct == pytest.approx(350.4836, abs=0.01)
    assert jun26.revenue_agrees == "disagrees"  # profit down, revenue up: opposite signs


def test_loss_in_the_previous_quarter_flags_a_quarter_with_profit_in_both_it_and_its_base():
    # 63MOONS 2025-03-31: a profit against a profit a year earlier, but the quarter just before
    # (2024-12-31) was a loss - events.csv reads "loss in quarter or base".
    rows = [
        row("63MOONS", "2024-03-31", profit=38236000.0, revenue=375280000.0),
        row("63MOONS", "2024-12-31", profit=-232023000.0, revenue=117761000.0),
        row("63MOONS", "2025-03-31", profit=109955000.0, revenue=136367000.0),
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    mar = results["2025-03-31"]
    assert mar.base_kind == "YoY"
    assert mar.loss_flag == "loss in quarter or base"


def test_qoq_measures_and_loss_flag_read_the_actual_previous_quarter_on_any_basis():
    # The base is the same-basis release a year earlier, but the previous quarter exists only on
    # the other basis: profit_qoq, revenue_qoq and the loss flag read that previous quarter.
    rows = [
        row("GAPCO", "2019-06-30", "S", profit=100.0, revenue=1000.0),
        row("GAPCO", "2020-03-31", "C", profit=-50.0, revenue=800.0),
        row("GAPCO", "2020-06-30", "S", profit=120.0, revenue=1200.0),
    ]
    results = {r.row.basis + r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    jun = results["S2020-06-30"]
    assert jun.base_kind == "YoY"
    assert jun.base_row.period_end.isoformat() == "2019-06-30"
    assert jun.profit_qoq_pct == pytest.approx(340.0)
    assert jun.revenue_qoq_pct == pytest.approx(50.0)
    assert jun.loss_flag == "loss in quarter or base"


def test_acceleration_compares_year_on_year_growth_even_for_qoq_based_quarters():
    # ABB 2025-06-30 (Standalone) to 2026-06-30 (Consolidated): from 2025-12-31 the direction
    # falls back to the previous quarter, yet events.csv still reads the acceleration - each
    # quarter's year-on-year profit change against the one before it, regardless of basis.
    rows = [
        row("ABB", "2022-06-30", "C", profit=1456700000.0, revenue=20978500000.0),
        row("ABB", "2024-06-30", "S", profit=4434900000.0, revenue=28308600000.0),
        row("ABB", "2024-09-30", "S", profit=4404500000.0, revenue=29121600000.0),
        row("ABB", "2024-12-31", "S", profit=5284100000.0, revenue=33649300000.0),
        row("ABB", "2025-03-31", "S", profit=4746300000.0, revenue=31595600000.0),
        row("ABB", "2025-06-30", "S", profit=3517400000.0, revenue=31754400000.0),
        row("ABB", "2025-09-30", "C", profit=4090400000.0, revenue=33107200000.0),
        row("ABB", "2025-12-31", "C", profit=4328500000.0, revenue=35570100000.0),
        row("ABB", "2026-03-31", "C", profit=17836500000.0, revenue=31840600000.0),
        row("ABB", "2026-06-30", "C", profit=3623000000.0, revenue=35588700000.0),
    ]
    results = {r.row.basis + r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    # 2025-09-30 C has no year-ago or previous quarter on its basis (only 2022-06-30), so it is
    # not answered, and 2025-12-31 has no answered prior quarter to compare against.
    assert results["C2025-09-30"].status == "no_previous_quarter"
    assert results["C2025-12-31"].base_kind == "QoQ"
    assert results["C2025-12-31"].acceleration == "n/a"
    assert results["C2026-03-31"].base_kind == "QoQ"
    assert results["C2026-03-31"].acceleration == "faster than prior quarter"  # 275.80 > -18.08
    assert results["C2026-06-30"].base_kind == "QoQ"
    assert results["C2026-06-30"].acceleration == "slower than prior quarter"  # 3.00 < 275.80


def test_revenue_comparison_ignores_basis_mismatch_on_profit():
    # ABB 2025-12-31 (Consolidated) vs 2024-12-31 (Non-Consolidated, i.e. Standalone): the basis
    # mismatch sends profit to its QoQ fallback, but revenue's own YoY change still reads against
    # the year-ago release regardless of basis.
    rows = [
        row("ABB", "2024-12-31", "S", profit=5284100000.0, revenue=33649300000.0),
        row("ABB", "2025-09-30", "C", profit=4090400000.0, revenue=33107200000.0),
        row("ABB", "2025-12-31", "C", profit=4328500000.0, revenue=35570100000.0),
    ]
    results = {r.row.basis + r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    dec = results["C2025-12-31"]
    assert dec.base_kind == "QoQ"  # the Standalone year-ago release does not count as "same basis"
    assert dec.profit_change_pct == pytest.approx(5.8209, abs=0.01)
    assert dec.direction == "up"
    assert dec.revenue_yoy_pct == pytest.approx(5.7083, abs=0.01)  # read against the Standalone release anyway
    assert dec.revenue_agrees == "agrees"


def test_revenue_flat_overrides_a_disagreeing_qoq_change():
    # ABB 2026-03-31: QoQ profit change is +312%, and the QoQ revenue change alone would read
    # "down" (disagrees), but the YoY-regardless-of-basis revenue change is flat, so that is what
    # revenue_agrees reads.
    rows = [
        row("ABB", "2025-03-31", "S", profit=4746300000.0, revenue=31595600000.0),
        row("ABB", "2025-12-31", "C", profit=4328500000.0, revenue=35570100000.0),
        row("ABB", "2026-03-31", "C", profit=17836500000.0, revenue=31840600000.0),
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    mar = results["2026-03-31"]
    assert mar.base_kind == "QoQ"
    assert mar.profit_change_pct == pytest.approx(312.07, abs=0.1)
    assert mar.direction == "up"
    assert mar.revenue_yoy_pct == pytest.approx(0.7754, abs=0.01)
    assert mar.revenue_agrees == "revenue flat"


def test_revenue_agrees_is_na_when_profit_is_flat():
    rows = [
        row("360ONE", "2024-09-30", profit=300000000.0, revenue=100000000.0),
        row("360ONE", "2025-09-30", profit=308000000.0, revenue=200000000.0),  # +2.67%: flat
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    sep = results["2025-09-30"]
    assert sep.direction == "flat"
    assert sep.revenue_agrees == "n/a"


def test_no_file_and_no_data_rows_are_not_answered():
    rows = [
        row("AADHARHFC", "2019-09-30", file="", profit=None, revenue=None, eps=None),
        row("JMFINANCIL", "2019-03-31", file="xbrl/JMFINANCIL/annual.xml", profit=None, revenue=None, eps=None),
    ]
    results = compute_company(rows, {}, {})
    by_symbol = {r.row.symbol: r for r in results}
    assert by_symbol["AADHARHFC"].status == "no_file"
    assert by_symbol["JMFINANCIL"].status == "no_data"
    assert not by_symbol["AADHARHFC"].ok
    assert not by_symbol["JMFINANCIL"].ok


def test_held_back_row_is_excluded_as_both_subject_and_base():
    dlf_file = "xbrl/DLF/same.xml"
    held_back = {("DLF", "C", date(2019, 3, 31)): date(2019, 6, 30)}
    rows = [
        row("DLF", "2018-12-31", profit=30000000.0, revenue=50000000.0),
        row("DLF", "2019-03-31", file=dlf_file, profit=41394000.0, revenue=60000000.0),  # held back
        row("DLF", "2019-06-30", file=dlf_file, profit=41394000.0, revenue=60000000.0),  # the real one
        row("DLF", "2019-09-30", profit=42000000.0, revenue=61000000.0),
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, held_back, {})}
    assert results["2019-03-31"].status == "held_back"

    # 2019-06-30 has no 2018-06-30 row, and its previous quarter is the held-back 2019-03-31 row,
    # so it has no base: 2018-12-31 is two quarters back.
    assert results["2019-06-30"].status == "no_previous_quarter"

    # 2019-09-30 must not use the held-back row as its QoQ base either - it reaches the real
    # 2019-06-30 release, which is not held back.
    sep19 = results["2019-09-30"]
    assert sep19.base_row.period_end.isoformat() == "2019-06-30"


def test_a_same_basis_release_older_than_the_previous_quarter_is_not_a_qoq_base():
    # ABB 2025-09-30 C: no 2024-09-30 C release, and the latest earlier Consolidated release is
    # 2022-06-30 - a three-year change, not a quarter-on-quarter one.
    rows = [
        row("ABB", "2022-06-30", "C", profit=1456700000.0, revenue=20978500000.0),
        row("ABB", "2025-06-30", "S", profit=3517400000.0, revenue=31754400000.0),
        row("ABB", "2025-09-30", "C", profit=4090400000.0, revenue=33107200000.0),
    ]
    results = {r.row.basis + r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    sep = results["C2025-09-30"]
    assert sep.status == "no_previous_quarter"
    assert not sep.ok
    assert sep.direction is None
    assert "2022-06-30" in sep.reason


def test_previous_quarter_measures_skip_a_release_older_than_the_previous_quarter():
    # 2019-12-31 has a year-ago base, but the latest earlier release is 2019-06-30, two quarters
    # back: it is not read as the previous quarter by profit_qoq, revenue_qoq, the loss flag or
    # acceleration.
    rows = [
        row("GAPCO", "2018-06-30", profit=80.0, revenue=900.0),
        row("GAPCO", "2018-12-31", profit=100.0, revenue=1000.0),
        row("GAPCO", "2019-06-30", profit=-50.0, revenue=800.0),
        row("GAPCO", "2019-12-31", profit=120.0, revenue=1200.0),
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    assert results["2019-06-30"].ok and results["2019-06-30"].profit_yoy_pct is not None
    dec = results["2019-12-31"]
    assert dec.base_kind == "YoY"
    assert dec.previous_row is None
    assert dec.profit_qoq_pct is None
    assert dec.revenue_qoq_pct is None
    assert dec.loss_flag == "profit in both"
    assert dec.acceleration == "n/a"

    measures = {m.name: m for m in build_answer(1, 4, 2, dec).measures}
    assert measures["profit_qoq"].status == "unavailable"
    assert measures["profit_qoq"].value is None
    assert measures["revenue_qoq"].status == "unavailable"
    assert measures["profit_yoy"].value == pytest.approx(20.0)


def test_undefined_base_when_base_profit_is_exactly_zero():
    rows = [
        row("ZEROCO", "2024-06-30", profit=0.0, revenue=10.0),
        row("ZEROCO", "2024-09-30", profit=5.0, revenue=10.0),
    ]
    results = {r.row.period_end.isoformat(): r for r in compute_company(rows, {}, {})}
    assert results["2024-09-30"].status == "undefined_base"


# HONASA's Jul-Sep 2025 filing gives April to September: 1,133.3 crore of revenue and 80.6 of profit.
HONASA = [
    row("HONASA", "2024-09-30", profit=-185752000.0, revenue=4618220000.0),
    row("HONASA", "2024-12-31", profit=260236000.0, revenue=5175096000.0),
    row("HONASA", "2025-06-30", profit=413250000.0, revenue=5952540000.0),
    row("HONASA", "2025-09-30", profit=805520000.0, revenue=11333170000.0),
    row("HONASA", "2025-12-31", profit=502000000.0, revenue=6015410000.0),
]


def test_honasa_july_september_2025_is_a_half_year_and_gets_no_direction():
    as_a_quarter = {r.row.period_end.isoformat(): r for r in compute_company(HONASA, {}, {})}
    assert as_a_quarter["2025-09-30"].profit_change_pct == pytest.approx(533.65, abs=0.01)

    flags = {("HONASA", "C", date(2025, 9, 30)): 6}
    results = {r.row.period_end.isoformat(): r for r in compute_company(HONASA, {}, flags)}
    sep = results["2025-09-30"]
    assert (sep.status, sep.reason) == ("not_a_quarter", "this filing gives only half-year figures")
    assert (sep.direction, sep.profit_change_pct, sep.revenue_yoy_pct, sep.loss_flag) == (None,) * 4

    # The quarter after keeps its year-ago base, and has no previous quarter to be read against.
    dec = results["2025-12-31"]
    assert (dec.base_used, dec.direction) == ("YoY vs 2412", "up")
    assert (dec.previous_row, dec.profit_qoq_pct, dec.revenue_qoq_pct) == (None, None, None)
    assert dec.acceleration == "n/a"
    qoq = {m.name: m for m in build_answer(1, 5, 2, dec).measures}["profit_qoq"]
    assert (qoq.status, qoq.reason) == ("unavailable", "the filing before this one does not give its quarter alone")


def test_wabag_july_september_2026_is_not_compared_with_the_half_year_before_it():
    # One of the 28 releases whose base was a half-year: 104.5 crore of profit read "down 30.6%"
    # against April to September 2025. With that left out it falls back to the previous quarter.
    rows = [
        row("WABAG", "2025-06-30", profit=658000000.0, revenue=7340000000.0),
        row("WABAG", "2025-09-30", profit=1506000000.0, revenue=15685000000.0),
        row("WABAG", "2026-06-30", profit=901000000.0, revenue=8868000000.0),
        row("WABAG", "2026-09-30", profit=1045000000.0, revenue=10002000000.0),
    ]
    before = compute_company(rows, {}, {})[-1]
    assert (before.base_used, before.direction) == ("YoY vs 2509", "down")
    assert before.profit_change_pct == pytest.approx(-30.61, abs=0.01)

    after = compute_company(rows, {}, {("WABAG", "C", date(2025, 9, 30)): 6})[-1]
    assert (after.base_used, after.direction) == ("QoQ vs 2606", "up")
    assert after.profit_change_pct == pytest.approx(15.98, abs=0.01)
    assert (after.profit_yoy_pct, after.revenue_yoy_pct) == (None, None)
    assert after.revenue_qoq_pct == pytest.approx(12.79, abs=0.01)
    assert (after.revenue_agrees, after.acceleration) == ("agrees", "n/a")


def test_a_filing_whose_period_is_not_settled_is_neither_answered_nor_a_base():
    rows = [
        row("PATELENG", "2019-03-31", profit=1541400000.0, revenue=23622000000.0),
        row("PATELENG", "2019-06-30", profit=421800000.0, revenue=6611300000.0),
    ]
    mar, jun = compute_company(rows, {}, {("PATELENG", "C", date(2019, 3, 31)): None})
    assert (mar.status, mar.reason) == (
        "period_not_settled", "what period this filing's figures cover is not settled"
    )
    assert jun.status == "no_base"
    assert jun.reason.endswith("the previous quarter's filing does not give that quarter's figures alone")


def test_a_loss_in_a_half_year_does_not_flag_the_quarter_after_it():
    rows = [
        row("GAPCO", "2024-12-31", profit=100.0),
        row("GAPCO", "2025-09-30", profit=-50.0),
        row("GAPCO", "2025-12-31", profit=120.0),
    ]
    dec = compute_company(rows, {}, {("GAPCO", "C", date(2025, 9, 30)): 6})[-1]
    assert dec.loss_flag == "profit in both"


def test_a_listed_release_with_no_file_or_no_figures_keeps_its_own_status():
    rows = [
        row("AADHARHFC", "2019-09-30", file="", profit=None, revenue=None, eps=None),
        row("AADHARHFC", "2019-12-31", profit=None, revenue=None, eps=None),
    ]
    flags = {("AADHARHFC", "C", r.period_end): None for r in rows}
    assert [r.status for r in compute_company(rows, {}, flags)] == ["no_file", "no_data"]
