"""The settled period length: the store's `filing.period_months` decides, not the file's dates alone.

PATELENG's filings are the case. Jan-Mar 2025 is dated Oct-Mar over figures that are the quarter's
(the store settled it at three months); Jan-Mar 2019 contradicts itself and is held back.
"""

from __future__ import annotations

import pytest

from test_instance import _context, _instance
from xbrltest import AT, FIXTURES, NAZARA, NOW, URL, Closes, Direction, add_shareholding, filing_id
from xbrltest import data_dir, no_network, xbrl_store  # noqa: F401  (pytest fixtures)
from tipcheckrecompute.direction import NOT_SETTLED
from tipcheckstore.save import Answer, Measure, RunSpec, save_run
from tipcheckxbrl.instance import read_instance
from tipcheckxbrl.run import BALANCE_SHEET_VERSION, ORIGIN, SETTLED_LIST, STUDY_ID, recompute_company

PATELENG = 3
# period_end, the settled length (None: held back), broadcast, file: the seed pack's own rows
PATELENG_FILINGS = [
    ("2019-03-31", None, "2019-05-07T18:55:56+05:30", "INDAS_43716_100155_30042019085902_WEB.xml"),
    ("2019-06-30", 3, "2019-08-14T16:25:24+05:30", "INDAS_47903_132149_14082019042524_WEB.xml"),
    ("2024-06-30", 3, "2024-08-13T16:32:33+05:30", "INDAS_111723_1223201_13082024043232.xml"),
    ("2024-09-30", 3, "2024-11-13T18:56:16+05:30", "INDAS_115747_1309492_13112024065615.xml"),
    ("2024-12-31", 3, "2025-02-12T18:35:40+05:30", "INDAS_120005_1380421_12022025063539.xml"),
    ("2025-03-31", 3, "2025-05-14T10:41:30+05:30", "INTEGRATED_FILING_INDAS_1438106_14052025104130_WEB.xml"),
]
MAR_2025 = FIXTURES / "raw/nse/results-xbrl/PATELENG" / PATELENG_FILINGS[-1][3]
# Prices made up for the test: what is checked is what they are divided by.
CLOSES = Closes({"2019-05-07": ("2019-05-06", 20.0), "2019-08-14": ("2019-08-13", 15.0),
                 "2025-05-14": ("2025-05-13", 40.0)})


@pytest.fixture
def store(xbrl_store):
    """The shared store plus PATELENG, its lengths as the seed settled them."""
    with xbrl_store:
        xbrl_store.execute("INSERT INTO company (company_id, display_name, created_at) VALUES (?, 'PATELENG', ?)",
                           (PATELENG, AT))
        xbrl_store.execute("INSERT INTO company_alias (company_id, kind, value) VALUES (?, 'nse_symbol', 'PATELENG')",
                           (PATELENG,))
        for period_end, months, broadcast, name in PATELENG_FILINGS:
            source_id = xbrl_store.execute(
                "INSERT INTO source (kind, locator, published_at, fetched_at, outcome, detail)"
                " VALUES ('nse_results_xbrl', ?, ?, ?, 'content', ?)",
                (f"raw/nse/results-xbrl/PATELENG/{name}", broadcast, AT, URL + name)).lastrowid
            filing = xbrl_store.execute(
                "INSERT INTO filing (company_id, kind, period_end, period_months, basis, xbrl_format,"
                " broadcast_at, source_id) VALUES (?, 'results', ?, ?, 'C', 'indas', ?, ?)",
                (PATELENG, period_end, months, broadcast, source_id)).lastrowid
            if months is None:
                _hold_back(xbrl_store, filing)
        add_shareholding(xbrl_store, PATELENG, "PATELENG", "2019-03-31", 164248506.0, "2019-04-16T18:10:09+05:30")
        add_shareholding(xbrl_store, PATELENG, "PATELENG", "2025-03-31", 844376117.0, "2025-04-15T15:47:24+05:30")
        _settled_list(xbrl_store, "1")
    return xbrl_store


def _hold_back(conn, filing: int) -> None:
    conn.executemany("INSERT INTO filing_fact (filing_id, concept, context, unit, status)"
                     " VALUES (?, ?, 'quarter', 'INR', 'held_back')", [(filing, "profit"), (filing, "revenue")])


def _settled_list(conn, sha256: str) -> int:
    return conn.execute("INSERT INTO source (kind, locator, sha256, fetched_at) VALUES ('study_file', ?, ?, ?)",
                        (SETTLED_LIST, sha256, AT)).lastrowid


def _run(conn, data_dir, company_id=PATELENG, *, now=NOW, directions=None):
    step1 = Direction({"2025-03-31": "down"} if directions is None else directions)
    return recompute_company(conn, company_id, data_dir, prices=CLOSES, step1=step1, now=lambda: now)


def _answer(conn, check: str, period_end: str, company_id=PATELENG):
    row = conn.execute("SELECT * FROM result WHERE company_id = ? AND check_id = ? AND subject = ?",
                       (company_id, check, f"release/{period_end}/C")).fetchone()
    if row is None:
        return None, {}
    return row, {m["name"]: m for m in conn.execute("SELECT * FROM measure WHERE result_id = ?", (row["result_id"],))}


# --- a quarter under half-year dates ------------------------------------------


def test_a_filing_settled_as_a_quarter_has_its_quarter_figures_and_margin(store, data_dir):
    report = _run(store, data_dir)
    _, m = _answer(store, "results_quality", "2025-03-31")
    assert m["margin"]["value"] == pytest.approx(13.546, abs=0.001)
    assert "exceptional loss" in m["signs_list"]["text"]
    assert report.disagreements == []


def test_a_trailing_year_over_a_filing_settled_as_a_quarter_works(store, data_dir):
    _run(store, data_dir)
    _, m = _answer(store, "valuation", "2025-03-31")
    # the owners' profit of the four quarters to Jan-Mar 2025, close to the full year the same file states
    assert m["ttm_profit"]["value"] == 2425810000.0
    assert m["ebitda_ttm"]["value"] == 7331900000.0
    assert m["pe"]["value"] == pytest.approx(844376117.0 * 40 / 2425810000.0)


def test_the_file_alone_gives_no_quarter_and_the_settled_length_restores_it():
    alone = read_instance(MAR_2025, "2025-03-31")
    assert (alone.quarter_context, alone.quarter) == ("not-quarter", {})
    settled = read_instance(MAR_2025, "2025-03-31", 3)
    assert settled.quarter_context == "settled"
    assert settled.quarter["RevenueFromOperations"] == 16118590000.0
    assert settled.ytd == alone.ytd and settled.ytd["RevenueFromOperations"] == 50933590000.0
    assert settled.balance == alone.balance


def test_misdated_quarter_figures_are_never_the_year_to_date(tmp_path):
    # A July-September quarter dated April-September: the dates are exactly the year to date's.
    path = _instance(
        tmp_path, _context("OneD", "2025-04-01", "2025-09-30") + _context("FourD", "2025-04-01", "2025-09-30"),
        '<in:DateOfStartOfFinancialYear contextRef="OneD">2025-04-01</in:DateOfStartOfFinancialYear>'
        '<in:ProfitLossForPeriod contextRef="OneD">5</in:ProfitLossForPeriod>'
        '<in:OtherIncome contextRef="OneD">1</in:OtherIncome>'
        '<in:ProfitLossForPeriod contextRef="FourD">9</in:ProfitLossForPeriod>')
    inst = read_instance(path, "2025-09-30", 3)
    assert inst.quarter == {"ProfitLossForPeriod": 5.0, "OtherIncome": 1.0}
    assert inst.ytd == {"ProfitLossForPeriod": 9.0}


# --- a filing whose period is not settled -------------------------------------


def test_a_held_back_filing_is_unanswerable_and_says_why(store, data_dir):
    report = _run(store, data_dir, directions={"2019-03-31": "up"})
    for check in ("results_quality", "balance_sheet", "valuation"):
        assert ("release/2019-03-31/C", NOT_SETTLED) in report.not_answered[check]
        assert _answer(store, check, "2019-03-31")[0] is None


def test_a_held_back_filing_is_never_part_of_a_trailing_year_or_a_balance_sheet(store, data_dir):
    report = _run(store, data_dir)
    _, m = _answer(store, "valuation", "2019-06-30")
    for name in ("ttm_profit", "pe", "ebitda_ttm", "ev_ebitda"):
        assert (m[name]["value"], m[name]["status"], m[name]["reason"]) == (
            None, "held_back", f"a quarter of the trailing twelve months: {NOT_SETTLED}")
    assert m["pb"]["status"] == "held_back"
    why = f"the balance-sheet filing is held_back: {NOT_SETTLED}"
    assert ("release/2019-06-30/C", why) in report.not_answered["balance_sheet"]


def test_a_held_back_filing_is_never_the_year_earlier_quarter(xbrl_store, data_dir):
    with xbrl_store:
        filing = filing_id(xbrl_store, NAZARA, "2024-09-30", "C")
        xbrl_store.execute("UPDATE filing SET period_months = NULL WHERE filing_id = ?", (filing,))
        _hold_back(xbrl_store, filing)
    _run(xbrl_store, data_dir, NAZARA, directions={"2025-09-30": "down"})
    _, m = _answer(xbrl_store, "results_quality", "2025-09-30", NAZARA)
    assert m["margin"]["status"] == "ok"
    assert (m["margin_change"]["value"], m["margin_change"]["status"], m["margin_change"]["reason"]) == (
        None, "held_back", f"the same quarter a year earlier: {NOT_SETTLED}")


def test_only_a_recomputes_own_answer_is_replaced_by_the_reason(store, data_dir):
    def answered(check: str, version: str, origin: str, study_id: str) -> None:
        with store:
            store.execute("INSERT OR IGNORE INTO check_def (check_id, version, title) VALUES (?, ?, 'x')", (check, version))
        name = {"balance_sheet": "de", "valuation": "pe"}[check]
        save_run(store, RunSpec(PATELENG, check, version, origin, AT, study_id=study_id), [
            Answer(PATELENG, check, f"release/{pe}/C", pe, measures=(Measure(name, value=1.0),),
                   inputs=(("filing", filing_id(store, PATELENG, pe, "C")),))
            for pe in ("2019-03-31", "2019-06-30")])

    answered("balance_sheet", "recompute-v3v4/1", ORIGIN, STUDY_ID)
    answered("valuation", "study:v4", "study_import", "v4")
    report = _run(store, data_dir)
    for period_end, why in (("2019-03-31", NOT_SETTLED),
                            ("2019-06-30", f"the balance-sheet filing is held_back: {NOT_SETTLED}")):
        row, m = _answer(store, "balance_sheet", period_end)
        assert (row["version"], row["status"], row["reason"], m) == (BALANCE_SHEET_VERSION, "held_back", why, {})
    assert report.answered["balance_sheet"] == 4   # the replaced ones are not counted as answered
    kept = store.execute("SELECT why, version FROM result_superseded WHERE why = 'check_version'"
                         " AND version = 'recompute-v3v4/1'").fetchall()
    assert len(kept) == 2
    assert _answer(store, "valuation", "2019-03-31")[0]["version"] == "study:v4"
    again = _run(store, data_dir, now="2026-12-30T22:00:00+05:30").outcomes["balance_sheet"]
    assert (again.added, again.overwritten, again.kept) == (0, 0, 0)


# --- everything else is read as before ----------------------------------------


def test_a_true_half_year_is_read_as_before(tmp_path):
    path = _instance(
        tmp_path, _context("OneD", "2026-04-01", "2026-09-30"),
        '<in:DateOfStartOfFinancialYear contextRef="OneD">2026-04-01</in:DateOfStartOfFinancialYear>'
        '<in:ProfitLossForPeriod contextRef="OneD">5</in:ProfitLossForPeriod>')
    inst = read_instance(path, "2026-09-30", 6)
    assert inst == read_instance(path, "2026-09-30")
    assert (inst.quarter_context, inst.quarter, inst.ytd) == ("not-quarter", {}, {"ProfitLossForPeriod": 5.0})


def test_a_filing_with_no_stored_length_and_not_held_back_is_read_by_its_dates(xbrl_store, data_dir):
    filing = filing_id(xbrl_store, NAZARA, "2025-09-30", "C")
    with xbrl_store:
        xbrl_store.execute("UPDATE filing SET period_months = NULL WHERE filing_id = ?", (filing,))
    _run(xbrl_store, data_dir, NAZARA, directions={"2025-09-30": "down"})
    _, m = _answer(xbrl_store, "results_quality", "2025-09-30", NAZARA)
    assert m["signs_list"]["text"] == "margin up; exceptional loss"
    # The same missing length, with the figures held back: now it is unanswerable.
    with xbrl_store:
        _hold_back(xbrl_store, filing)
    report = _run(xbrl_store, data_dir, NAZARA, directions={"2025-09-30": "down"})
    assert ("release/2025-09-30/C", NOT_SETTLED) in report.not_answered["balance_sheet"]


def test_a_file_that_contradicts_the_store_is_read_as_filed_and_listed(xbrl_store, data_dir):
    with xbrl_store:
        xbrl_store.execute("UPDATE filing SET period_months = 6 WHERE filing_id = ?",
                           (filing_id(xbrl_store, NAZARA, "2025-09-30", "C"),))
    report = _run(xbrl_store, data_dir, NAZARA, directions={"2025-09-30": "down"})
    assert report.disagreements == [
        ("release/2025-09-30/C", "settled at 6 months, but the file gives a quarter's figures")]
    assert _answer(xbrl_store, "results_quality", "2025-09-30", NAZARA)[1]["margin"]["status"] == "ok"


@pytest.mark.parametrize("start, months, why", [
    ("2026-08-01", 3, "settled as a quarter, but the file's main period is 60 days"),
    ("2025-10-01", 6, "settled at 6 months, but the file's main period is 364 days"),
])
def test_other_lengths_that_disagree_are_listed_not_guessed(tmp_path, start, months, why):
    path = _instance(tmp_path, _context("OneD", start, "2026-09-30"),
                     '<in:ProfitLossForPeriod contextRef="OneD">5</in:ProfitLossForPeriod>')
    inst = read_instance(path, "2026-09-30", months)
    assert (inst.quarter, inst.disagreement) == ({}, why)


def test_an_undated_main_period_settled_at_six_months_is_not_the_quarter(tmp_path):
    path = _instance(tmp_path, "", '<in:ProfitLossForPeriod contextRef="OneD">5</in:ProfitLossForPeriod>')
    inst = read_instance(path, "2026-09-30", 6)
    assert (inst.quarter_context, inst.quarter, inst.disagreement) == ("not-quarter", {}, None)


def test_settling_a_filing_later_changes_the_answers_that_read_it(store, data_dir):
    # Answered while the store still had this half-year as a quarter; then a newer seed settles it.
    filing = filing_id(store, PATELENG, "2025-03-31", "C")
    with store:
        store.execute("DELETE FROM source WHERE locator = ?", (SETTLED_LIST,))
    _run(store, data_dir)
    assert _answer(store, "valuation", "2025-03-31")[1]["pe"]["status"] == "ok"
    with store:
        store.execute("UPDATE filing SET period_months = 6 WHERE filing_id = ?", (filing,))
        settled = _settled_list(store, "2")
    _run(store, data_dir, now="2026-12-30T22:00:00+05:30")
    for check, measure in (("results_quality", "margin"), ("valuation", "pe")):
        row, m = _answer(store, check, "2025-03-31")
        assert m[measure]["status"] == "not_in_filing"
        assert store.execute("SELECT 1 FROM result_input WHERE result_id = ? AND kind = 'source' AND ref = ?",
                             (row["result_id"], settled)).fetchone()
