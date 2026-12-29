"""The recompute wired to a real (if tiny) store: company and filing lookups, `save_run`'s
cache-hit re-run rule, and the "listed, not guessed" diagnostics for what it could not answer."""

from __future__ import annotations

from conftest import add_filing
from recomputetest import AT

from tipcheckrecompute.answers import CHECK_ID, ORIGIN, STUDY_ID, VERSION
from tipcheckrecompute.run import recompute_results_direction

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
