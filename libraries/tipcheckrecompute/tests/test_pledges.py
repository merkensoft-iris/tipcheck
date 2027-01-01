"""The v5 pledge method (recompute step 6): shareholding facts in, pledge measures out."""

from __future__ import annotations

from recomputetest import AT, add_shareholding_filing
from tipcheckrecompute.pledges import (
    STUDY_ID,
    VERSION,
    NO_QUARTER_END,
    company_answers,
    recompute_all,
    recompute_company,
)


def _measures(store, subject: str) -> dict[str, tuple]:
    rows = store.execute(
        "SELECT m.name, m.value, m.status, m.reason FROM measure m"
        "  JOIN result r USING (result_id)"
        " WHERE r.company_id = 1 AND r.check_id = 'shareholding' AND r.subject = ?",
        (subject,),
    ).fetchall()
    return {row["name"]: (row["value"], row["status"], row["reason"]) for row in rows}


def test_a_company_with_no_shareholding_filing_is_not_run(store):
    assert recompute_company(store, 1, started_at=AT) is None
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == 0


def test_nazaras_quarter_matches_the_design_check(store):
    """NAZARA 2026-09-30: promoters 33.98%, pledged 87.7% of theirs, 29.8% of all (design-report.md:496)."""
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=384696024.0, promoter_shares=130727212.0, promoter_pct=33.981950382726076,
        enc_status="number", enc_shares=114699640.0,
    )
    outcome = recompute_company(store, 1, started_at=AT)
    assert outcome is not None and outcome.added == 1

    run = store.execute("SELECT * FROM check_run").fetchone()
    assert run["origin"] == "recomputed" and run["study_id"] == STUDY_ID and run["version"] == VERSION
    assert run["status"] == "done" and run["reason"] is None

    result = store.execute(
        "SELECT * FROM result WHERE company_id = 1 AND check_id = 'shareholding'"
    ).fetchone()
    assert result["subject"] == "shp/2026-09-30" and result["subject_date"] == "2026-09-30"

    measures = _measures(store, "shp/2026-09-30")
    assert round(measures["promoter_pct"][0], 2) == 33.98
    assert round(measures["encumbered_pct_of_promoter"][0], 1) == 87.7
    assert round(measures["encumbered_pct_of_all"][0], 1) == 29.8
    assert measures["promoter_change"][1] == "not_measured", "no earlier filing to change from"
    assert measures["encumbered_change"][1] == "not_measured"


def test_an_event_filing_off_the_quarter_end_is_not_its_own_subject(store):
    """NAZARA's 12 Oct event filing must not displace, or add beside, the quarter-end one."""
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=384696024.0, promoter_shares=130727212.0, promoter_pct=33.98,
        enc_status="number", enc_shares=114699640.0,
    )
    add_shareholding_filing(
        store, 1, "2026-10-12", "2026-10-21T17:10:33+05:30",
        total_shares=408577735.0, promoter_shares=130727212.0, promoter_pct=32.00,
        enc_status="number", enc_shares=114699640.0,
    )
    recompute_company(store, 1, started_at=AT)
    subjects = {
        row["subject"]
        for row in store.execute("SELECT subject FROM result WHERE check_id = 'shareholding'")
    }
    assert subjects == {"shp/2026-09-30"}


def test_a_revised_filing_replaces_the_original_for_the_same_quarter(store):
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=384696024.0, promoter_shares=130727212.0, promoter_pct=33.98,
        enc_status="number", enc_shares=114699640.0,
    )
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-12-03T11:34:29+05:30",
        total_shares=384696024.0, promoter_shares=120000000.0, promoter_pct=31.19,
        enc_status="number", enc_shares=100000000.0,
    )
    recompute_company(store, 1, started_at=AT)
    assert store.execute(
        "SELECT count(*) FROM result WHERE check_id = 'shareholding'"
    ).fetchone()[0] == 1
    measures = _measures(store, "shp/2026-09-30")
    assert round(measures["promoter_pct"][0], 2) == 31.19, "the latest-broadcast filing wins"


def test_the_change_measures_compare_to_the_previous_quarter(store):
    add_shareholding_filing(
        store, 1, "2026-06-30", "2026-07-20T00:00:00+05:30",
        total_shares=380000000.0, promoter_shares=130000000.0, promoter_pct=34.21,
        enc_status="number", enc_shares=100000000.0,
    )
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=384696024.0, promoter_shares=130727212.0, promoter_pct=33.98,
        enc_status="number", enc_shares=114699640.0,
    )
    recompute_company(store, 1, started_at=AT)
    measures = _measures(store, "shp/2026-09-30")
    assert measures["promoter_change"][1] == "ok"
    assert round(measures["promoter_change"][0], 2) == round(33.98 - 34.21, 2)
    assert measures["encumbered_change"][1] == "ok"


def test_the_encumbered_measures_count_the_whole_encumbrance_not_the_pledge_alone(store):
    """v5 divides `enc_shares`: 30 pledged plus 10 under a non-disposal undertaking is 40 encumbered."""
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=200.0, promoter_shares=100.0, promoter_pct=50.0,
        enc_status="number", enc_shares=40.0, pledge_shares=30.0, ndu_shares=10.0,
    )
    recompute_company(store, 1, started_at=AT)
    measures = _measures(store, "shp/2026-09-30")
    assert measures["encumbered_pct_of_promoter"] == (40.0, "ok", None)
    assert measures["encumbered_pct_of_all"] == (20.0, "ok", None)


def test_an_encumbrance_with_no_pledge_at_all_is_still_counted(store):
    """The seed's first shareholding row: a non-disposal undertaking only, `pledge_shares` empty."""
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=200.0, promoter_shares=100.0, promoter_pct=50.0,
        enc_status="number", enc_shares=25.0, pledge_shares=None, ndu_shares=25.0,
    )
    recompute_company(store, 1, started_at=AT)
    measures = _measures(store, "shp/2026-09-30")
    assert measures["encumbered_pct_of_promoter"] == (25.0, "ok", None)
    assert measures["encumbered_pct_of_all"] == (12.5, "ok", None)


def test_declared_none_is_an_ok_zero_not_a_missing_number(store):
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="declared_none",
    )
    recompute_company(store, 1, started_at=AT)
    measures = _measures(store, "shp/2026-09-30")
    assert measures["encumbered_pct_of_promoter"] == (0.0, "ok", None)
    assert measures["encumbered_pct_of_all"] == (0.0, "ok", None)


def test_a_filing_with_no_file_or_a_parse_error_is_not_written_and_the_run_is_partial(store):
    add_shareholding_filing(
        store, 1, "2026-03-31", "2026-04-20T00:00:00+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="no_file",
    )
    add_shareholding_filing(
        store, 1, "2026-06-30", "2026-07-20T00:00:00+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="parse_error",
    )
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="no_file",
    )
    add_shareholding_filing(
        store, 1, "2026-12-31", "2027-01-21T00:00:00+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="declared_none",
    )
    outcome = recompute_company(store, 1, started_at=AT)
    assert outcome.added == 1
    subjects = {
        row["subject"]
        for row in store.execute("SELECT subject FROM result WHERE check_id = 'shareholding'")
    }
    assert subjects == {"shp/2026-12-31"}
    run = store.execute("SELECT status, reason FROM check_run").fetchone()
    assert run["status"] == "partial"
    assert run["reason"] == (
        "not written: encumbrance section could not be parsed: 1; no XBRL file: 2"
    )


def test_a_change_measure_carries_forward_a_not_ok_previous_status(store):
    add_shareholding_filing(
        store, 1, "2026-06-30", "2026-07-20T00:00:00+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="no_file",
    )
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=100.0, promoter_shares=62.0, promoter_pct=62.0,
        enc_status="number", enc_shares=10.0,
    )
    recompute_company(store, 1, started_at=AT)
    measures = _measures(store, "shp/2026-09-30")
    assert measures["encumbered_change"][1] == "unavailable", "the previous quarter's figure was unavailable"
    assert "shp/2026-06-30" not in {
        row["subject"] for row in store.execute("SELECT subject FROM result")
    }


def test_a_re_run_with_the_same_filings_writes_nothing(store):
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="declared_none",
    )
    recompute_company(store, 1, started_at=AT)
    before = store.execute("SELECT count(*) FROM check_run").fetchone()[0]
    outcome = recompute_company(store, 1, started_at="2026-12-15T00:00:00+05:30")
    assert outcome.wrote == 0 and outcome.skipped == 1
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == before


def test_recompute_all_reports_companies_with_no_quarter_end_filing(store):
    store.execute(
        "INSERT INTO company (company_id, display_name, created_at) VALUES (2, 'OTHERCO', ?)",
        (AT,),
    )
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="declared_none",
    )
    add_shareholding_filing(
        store, 2, "2026-10-12", "2026-10-21T17:10:33+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="declared_none",
    )
    summary = recompute_all(store, started_at=AT)
    assert summary.companies_run == 1
    assert summary.companies_with_no_quarter_end_filing == [2]
    assert summary.added == 1
    assert summary.left_out == {NO_QUARTER_END: 1}


def test_recompute_all_counts_left_out_subjects_and_marks_only_that_run_partial(store):
    store.execute(
        "INSERT INTO company (company_id, display_name, created_at) VALUES (2, 'OTHERCO', ?)",
        (AT,),
    )
    add_shareholding_filing(
        store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="declared_none",
    )
    add_shareholding_filing(
        store, 2, "2026-06-30", "2026-07-20T00:00:00+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="no_file",
    )
    add_shareholding_filing(
        store, 2, "2026-09-30", "2026-10-21T17:03:47+05:30",
        total_shares=100.0, promoter_shares=60.0, promoter_pct=60.0,
        enc_status="declared_none",
    )
    summary = recompute_all(store, started_at=AT)
    assert summary.companies_run == 2 and summary.added == 2
    assert summary.left_out == {"no XBRL file": 1}
    runs = {
        row["company_id"]: (row["status"], row["reason"])
        for row in store.execute("SELECT company_id, status, reason FROM check_run")
    }
    assert runs == {1: ("done", None), 2: ("partial", "not written: no XBRL file: 1")}


def test_company_answers_reads_from_a_date_and_names_the_file_each_quarter_was_read_from(store):
    """The app's card 3 runs the method through `company_answers`: quarters from 2018, each answered
    only once its file is read, and the file (its own, and the earlier one's) among its inputs."""
    earlier = add_shareholding_filing(
        store, 1, "2017-12-31", "2018-01-20T17:00:00+05:30",
        total_shares=100.0, promoter_shares=40.0, promoter_pct=40.0, enc_status="declared_none", enc_shares=0.0,
    )
    read_one = add_shareholding_filing(
        store, 1, "2018-03-31", "2018-04-20T17:00:00+05:30",
        total_shares=100.0, promoter_shares=42.0, promoter_pct=42.0, enc_status="declared_none", enc_shares=0.0,
    )
    not_here = add_shareholding_filing(
        store, 1, "2018-06-30", "2018-07-20T17:00:00+05:30",
        total_shares=100.0, promoter_shares=42.0, promoter_pct=42.0, enc_status="declared_none", enc_shares=0.0,
    )
    files = {earlier: 901, read_one: 902, not_here: "file not fetched yet"}
    answers, left_out = company_answers(store, 1, since="2018-01-01", file_of=files.__getitem__)
    (answer,) = answers
    assert answer.subject == "shp/2018-03-31"
    assert sorted(answer.inputs) == [("filing", earlier), ("filing", read_one), ("source", 901), ("source", 902)]
    change = next(m for m in answer.measures if m.name == "promoter_change")
    assert change.value == 2.0  # the 2017 filing is still the one it is compared with
    assert left_out == {"file not fetched yet": 1}

    # Without either, it is the recompute's own reading: every quarter, the filings its only inputs.
    answers, left_out = company_answers(store, 1)
    assert [a.subject for a in answers] == ["shp/2017-12-31", "shp/2018-03-31", "shp/2018-06-30"]
    assert all(kind == "filing" for a in answers for kind, _ in a.inputs) and not left_out
