"""The recompute wired to a real (if tiny) store: company and filing lookups, `save_run`'s
cache-hit re-run rule, and the "listed, not guessed" diagnostics for what it could not answer."""

from __future__ import annotations

import csv
import json

import pytest
from conftest import add_filing
from recomputetest import AT, ROOT

from tipcheckrecompute.answers import CHECK_ID, ORIGIN, STUDY_ID, VERSION
from tipcheckrecompute.run import recompute_results_direction
from tipcheckstore import Answer, Measure, RunSpec, save_run
from tipcheckstore.read import card_results_quality

FINANCIALS_HEADER = "symbol,source,period_end,cons,kind,audited,broadcast,xbrl,file,eps,revenue,profit,board,quarter_context\n"
NO_FILE_XBRL = "https://nsearchives.nseindia.in/corporate/xbrl/-"


def _row(symbol, period_end, *, profit="", revenue="", file=None, xbrl="https://nsearchives.nseindia.in/corporate/xbrl/x"):
    if file is None:
        file = f"xbrl/{symbol}/{period_end}.xml"  # each release its own file, unless a test says otherwise
    return f"{symbol},integrated,{period_end},Consolidated,Original,Un-Audited,,{xbrl},{file},1.0,{revenue},{profit},,yes\n"


def _financials_csv(tmp_path):
    path = tmp_path / "financials.csv"
    path.write_text(
        FINANCIALS_HEADER
        + _row("AADHARHFC", "31-MAR-2024", profit="2017600000.0", revenue="6917900000.0")
        + _row("AADHARHFC", "30-JUN-2024", profit="2001400000.0", revenue="7131400000.0")
        + _row("AADHARHFC", "30-SEP-2024", profit="2275100000.0", revenue="7642700000.0")
        + _row("AADHARHFC", "31-DEC-2024", profit="2393400000.0", revenue="7976100000.0")
        + _row("AADHARHFC", "31-MAR-2025", profit="2448400000.0", revenue="8326100000.0")
        + _row("AADHARHFC", "30-JUN-2025", profit="2372800000.0", revenue="8481800000.0")
        + _row("AADHARHFC", "30-SEP-2019", profit="", revenue="", file="", xbrl=NO_FILE_XBRL)
        + _row("UNKNOWNCO", "31-MAR-2024", profit="1000.0", revenue="2000.0")
    )
    return path


def _seed_aadharhfc_filings(store):
    for period_end in (
        "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30",
    ):
        add_filing(store, 3, period_end)


def test_recompute_writes_answers_marks_partial_and_lists_what_it_could_not_answer(store, tmp_path):
    _seed_aadharhfc_filings(store)
    financials = _financials_csv(tmp_path)

    report = recompute_results_direction(store, financials, AT)

    assert report.companies_seen == 2
    assert report.companies_recomputed == 1
    assert report.companies_unresolved == ["UNKNOWNCO"]
    assert report.answered == 5  # 2024-03-31 has no base at all, and is not written

    statuses = {(u.symbol, u.period_end): u.status for u in report.unanswered}
    assert statuses[("AADHARHFC", "2024-03-31")] == "no_base"
    assert statuses[("AADHARHFC", "2019-09-30")] == "no_file"
    assert statuses[("UNKNOWNCO", "2024-03-31")] == "no_filing_in_store"

    run = store.execute(
        "SELECT * FROM check_run WHERE company_id = 3 AND check_id = ?", (CHECK_ID,)
    ).fetchone()
    assert run["version"] == VERSION
    assert run["origin"] == ORIGIN
    assert run["study_id"] == STUDY_ID
    assert run["status"] == "partial"
    assert "no_base" in run["reason"] and "no_file" in run["reason"]
    assert run["n_added"] == 5

    results = store.execute(
        "SELECT subject, code FROM result WHERE company_id = 3 AND check_id = ? ORDER BY subject",
        (CHECK_ID,),
    ).fetchall()
    by_subject = {row["subject"]: row["code"] for row in results}
    assert by_subject["release/2024-06-30/C"] == "flat"
    assert by_subject["release/2024-12-31/C"] == "up"
    assert len(results) == 5

    dec_result_id = store.execute(
        "SELECT result_id FROM result WHERE subject = 'release/2024-12-31/C'"
    ).fetchone()["result_id"]
    measures = {
        row["name"]: (row["value"], row["text"])
        for row in store.execute(
            "SELECT name, value, text FROM measure WHERE result_id = ?", (dec_result_id,)
        )
    }
    assert measures["direction"] == (None, "up")
    assert measures["acceleration"] == (None, "n/a")
    assert measures["loss_flag"] == (None, "profit in both")
    assert measures["profit"][0] == 2393400000.0
    assert measures["profit_base"][0] == 2275100000.0

    inputs = {
        (row["kind"], row["ref"])
        for row in store.execute(
            "SELECT kind, ref FROM result_input WHERE result_id = ?", (dec_result_id,)
        )
    }
    dec_filing_id = store.execute(
        "SELECT filing_id FROM filing WHERE company_id = 3 AND period_end = '2024-12-31'"
    ).fetchone()["filing_id"]
    sep_filing_id = store.execute(
        "SELECT filing_id FROM filing WHERE company_id = 3 AND period_end = '2024-09-30'"
    ).fetchone()["filing_id"]
    assert inputs == {("filing", dec_filing_id), ("filing", sep_filing_id)}


def test_a_second_run_with_the_same_inputs_writes_nothing_new(store, tmp_path):
    _seed_aadharhfc_filings(store)
    financials = _financials_csv(tmp_path)

    recompute_results_direction(store, financials, AT)
    before = store.execute("SELECT count(*) AS n FROM check_run").fetchone()["n"]
    before_results = store.execute("SELECT count(*) AS n FROM result").fetchone()["n"]

    second_report = recompute_results_direction(store, financials, "2026-12-15T00:00:00+05:30")

    after = store.execute("SELECT count(*) AS n FROM check_run").fetchone()["n"]
    after_results = store.execute("SELECT count(*) AS n FROM result").fetchone()["n"]
    # The cache hit: same version, same inputs digest, nothing written. The run is still partial,
    # so it gets its own zero-count row carrying the reason (docs/store.md rule 6).
    assert after == before + 1
    latest = store.execute(
        "SELECT status, reason, n_added, n_overwritten, n_kept FROM check_run ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    assert latest["status"] == "partial"
    assert latest["reason"]
    assert (latest["n_added"], latest["n_overwritten"], latest["n_kept"]) == (0, 0, 0)
    assert after_results == before_results
    assert second_report.companies_recomputed == 0
    assert second_report.answered == 0


# --- filings that are not one quarter's, on a fresh store and on one the old recompute ran over -----

LATER = "2026-12-29T00:00:00+05:30"
OLD = "recompute-v3v4/1"
STUDY = "study:weighted-selection-breakout"
HALF_YEAR = "this filing gives only half-year figures"

# period end, months the filing covers, profit, revenue - from financials.csv
COMPANIES = {
    "HONASA": [
        ("30-SEP-2024", "2024-09-30", 3, -185752000.0, 4618220000.0),
        ("30-JUN-2025", "2025-06-30", 3, 413250000.0, 5952540000.0),
        ("30-SEP-2025", "2025-09-30", 6, 805520000.0, 11333170000.0),
    ],
    "ARSSBL": [
        ("30-JUN-2025", "2025-06-30", 3, 228143000.0, 2011063000.0),
        ("30-SEP-2025", "2025-09-30", 6, 507155000.0, 4283083000.0),
        ("31-DEC-2025", "2025-12-31", 3, 370040000.0, 2481990000.0),
    ],
    "AXISBANK": [
        ("30-SEP-2024", "2024-09-30", 3, 74089000000.0, 316010500000.0),
        ("30-SEP-2025", "2025-09-30", 3, 55575100000.0, 323097700000.0),
    ],
    "63MOONS": [
        ("30-JUN-2025", "2025-06-30", 3, -26015000.0, 304485000.0),
        ("30-JUN-2026", "2026-06-30", 3, -475598000.0, 1371655000.0),
    ],
    "DEEPAKFERT": [
        ("30-JUN-2025", "2025-06-30", 3, 2438600000.0, 26587500000.0),
        ("30-JUN-2026", "2026-06-30", 3, 4900400000.0, 32562600000.0),
        ("30-SEP-2026", "2026-09-30", 6, 8838000000.0, 65902200000.0),
    ],
}


def _company(store, tmp_path, symbol):
    """One company, its filings with their lengths, and the financials.csv that lists them."""
    rows = COMPANIES[symbol]
    with store:
        company_id = store.execute(
            "INSERT INTO company (display_name, created_at) VALUES (?, ?)", (symbol, AT)
        ).lastrowid
        store.execute(
            "INSERT INTO company_alias (company_id, kind, value) VALUES (?, 'nse_symbol', ?)", (company_id, symbol)
        )
        store.executemany(
            "INSERT INTO check_def (check_id, version, title) VALUES (?, ?, 'x')", [(CHECK_ID, OLD), (CHECK_ID, STUDY)]
        )
        store.executemany(
            "INSERT INTO measure_def (name, label, unit, check_id) VALUES (?, ?, 'text', ?)",
            [("direction", "Direction", CHECK_ID), ("margin", "Operating margin", CHECK_ID)],
        )
    for _, period_end, months, _, _ in rows:
        add_filing(store, company_id, period_end, months=months)
    path = tmp_path / "financials.csv"
    path.write_text(
        FINANCIALS_HEADER + "".join(_row(symbol, day, profit=p, revenue=r) for day, _, _, p, r in rows)
    )
    return company_id, path


def _already_answered(store, company_id, period_end, code, version, origin):
    """The answer a store already holds for a release, with step 5's margin beside the direction."""
    filing_id = store.execute(
        "SELECT filing_id FROM filing WHERE company_id = ? AND period_end = ?", (company_id, period_end)
    ).fetchone()["filing_id"]
    subject = f"release/{period_end}/C"
    save_run(
        store,
        RunSpec(company_id, CHECK_ID, version, origin, AT),
        [Answer(company_id, CHECK_ID, subject, period_end, code=code, inputs=[("filing", filing_id)],
                measures=[Measure("direction", text=code), Measure("margin", value=7.1)])],
    )


def _current(store, company_id, period_end):
    row = store.execute(
        "SELECT * FROM result WHERE company_id = ? AND subject = ?", (company_id, f"release/{period_end}/C")
    ).fetchone()
    if row is None:
        return None
    measures = [
        m["name"] for m in store.execute("SELECT name FROM measure WHERE result_id = ?", (row["result_id"],))
    ]
    return row["version"], row["status"], row["code"], row["reason"], measures


@pytest.mark.parametrize(
    "symbol, period_end, status, reason",
    [
        ("HONASA", "2025-09-30", "not_in_filing", HALF_YEAR),
        ("ARSSBL", "2025-12-31", "unavailable",
         "no year-ago or previous quarter on this basis to compare profit against; the latest earlier"
         " release on this basis is 2025-06-30; the 2025-09-30 filing does not give that quarter's figures alone"),
    ],
)
def test_an_earlier_recomputes_answer_is_replaced_by_the_reason_there_is_none(
    store, tmp_path, symbol, period_end, status, reason
):
    company_id, financials = _company(store, tmp_path, symbol)
    _already_answered(store, company_id, period_end, "up", OLD, "recomputed")

    report = recompute_results_direction(store, financials, LATER)
    assert _current(store, company_id, period_end) == (VERSION, status, None, reason, [])
    assert report.withdrawn == 1
    kept = store.execute("SELECT why, version, code, measures FROM result_superseded").fetchall()
    assert [(k["why"], k["version"], k["code"]) for k in kept] == [("check_version", OLD, "up")]
    assert set(json.loads(kept[0]["measures"])) == {"direction", "margin"}

    answers = store.execute("SELECT * FROM result ORDER BY result_id").fetchall()
    again = recompute_results_direction(store, financials, LATER)
    assert (again.answered, again.withdrawn) == (0, 0)
    assert store.execute("SELECT * FROM result ORDER BY result_id").fetchall() == answers


@pytest.mark.parametrize("version, origin", [(STUDY, "study_import"), (OLD, "app")])
def test_an_answer_no_recompute_wrote_stays_where_the_release_is_unanswerable(store, tmp_path, version, origin):
    company_id, financials = _company(store, tmp_path, "HONASA")
    _already_answered(store, company_id, "2025-09-30", "n/a", version, origin)
    before = _current(store, company_id, "2025-09-30")
    report = recompute_results_direction(store, financials, LATER)
    assert _current(store, company_id, "2025-09-30") == before
    assert report.withdrawn == 0
    assert [(u.period_end, u.status, u.reason) for u in report.unanswered if u.period_end == "2025-09-30"] == [
        ("2025-09-30", "not_a_quarter", HALF_YEAR)
    ]


def test_the_lengths_used_here_are_the_committed_seeds():
    with open(ROOT / "seed" / "2026-12-v2" / "filing.csv", newline="", encoding="utf-8") as f:
        seed = {
            (r["company_key"], r["period_end"]): r["period_months"]
            for r in csv.DictReader(f)
            if r["kind"] == "results" and r["basis"] == "C" and r["company_key"] in COMPANIES
        }
    for symbol, rows in COMPANIES.items():
        assert {end: seed[symbol, end] for _, end, *_ in rows} == {end: str(m) for _, end, m, *_ in rows}


@pytest.mark.parametrize(
    "symbol, period_end, code, change",
    [
        # Its filing is dated April to September over the quarter's own figures: the store has settled
        # it as a quarter, so it stays answered.
        ("AXISBANK", "2025-09-30", "down", -24.99),
        ("63MOONS", "2026-06-30", "down", -1728.17),  # a company with nothing to settle
    ],
)
def test_a_release_whose_figures_are_the_quarters_stays_answered(store, tmp_path, symbol, period_end, code, change):
    company_id, financials = _company(store, tmp_path, symbol)
    recompute_results_direction(store, financials, LATER)
    version, status, current, _, _ = _current(store, company_id, period_end)
    assert (version, status, current) == (VERSION, "ok", code)
    measured = store.execute(
        "SELECT value FROM measure JOIN result USING (result_id) WHERE company_id = ? AND name = 'profit_change'",
        (company_id,),
    ).fetchall()
    assert [m["value"] for m in measured] == [pytest.approx(change, abs=0.01)]


def test_an_unanswerable_latest_release_does_not_take_the_card_from_the_quarter_before_it(store, tmp_path):
    company_id, financials = _company(store, tmp_path, "DEEPAKFERT")
    recompute_results_direction(store, financials, LATER)
    latest = card_results_quality(store, company_id)["latest"]["result"]
    assert (latest["subject_date"], latest["code"]) == ("2026-06-30", "up")
    assert _current(store, company_id, "2026-09-30") is None
