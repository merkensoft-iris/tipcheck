"""The save routine's rules, including the five re-run cases the design names.

Each case is run against a real store: the rule is not asserted in the abstract but by writing,
re-writing and reading back what a card would show.
"""

from __future__ import annotations

import pytest

from storetest import AT, add_filing, add_series, add_source
from tipcheckstore import read
from tipcheckstore.save import Answer, Correction, Measure, RunSpec, save_run

STUDY = "study:results-reaction-18-v4-forward"
LATER = "2027-01-24T09:00:00+05:30"
LATER_STILL = "2027-01-25T09:00:00+05:30"
LATEST = "2027-01-26T09:00:00+05:30"


def run_spec(version=STUDY, origin="study_import", started_at=AT, **kw) -> RunSpec:
    return RunSpec(
        company_id=1, check_id="vs_market", version=version, origin=origin,
        started_at=started_at, study_id=kw.pop("study_id", "results-reaction-18-v4-forward"), **kw
    )


def answer(inputs, *, value=1.0, status="ok", subject="release/2026-09-30/C") -> Answer:
    return Answer(
        company_id=1, check_id="vs_market", subject=subject, subject_date="2026-09-30",
        code="ok", measures=[Measure("fwd21_x_nb", value=value, status=status)], inputs=inputs,
    )


def test_an_answer_with_no_subject_yet_is_added(store, source):
    outcome = save_run(store, run_spec(), [answer([("source", source)])])
    assert (outcome.added, outcome.skipped, outcome.kept) == (1, 0, 0)
    assert outcome.run_id is not None
    row = store.execute("SELECT * FROM result").fetchone()
    assert row["run_id"] == outcome.run_id and row["version"] == STUDY


def test_case_1_the_same_inputs_again_write_nothing_and_add_no_run(store, source):
    save_run(store, run_spec(), [answer([("source", source)])])
    before = store.execute("SELECT count(*) FROM check_run").fetchone()[0]
    outcome = save_run(store, run_spec(started_at=LATER), [answer([("source", source)])])
    assert outcome.run_id is None and outcome.skipped == 1 and outcome.wrote == 0
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == before
    assert store.execute("SELECT last_checked_at FROM check_run").fetchone()[0] == LATER


def test_case_1_a_cache_hit_is_not_decided_by_the_measures(store, source):
    """The digest is over the inputs, so the same inputs skip even if the number would differ."""
    save_run(store, run_spec(), [answer([("source", source)], value=1.0)])
    outcome = save_run(store, run_spec(), [answer([("source", source)], value=99.0)])
    assert outcome.skipped == 1
    assert store.execute("SELECT value FROM measure").fetchone()[0] == 1.0


def test_case_2_a_new_quarter_adds_only_its_own_subject(store, source):
    save_run(store, run_spec(), [answer([("source", source)])])
    outcome = save_run(
        store, run_spec(started_at=LATER),
        [answer([("source", source)]), answer([("source", source)], subject="release/2026-12-31/C")],
    )
    assert (outcome.added, outcome.skipped) == (1, 1)
    assert store.execute("SELECT count(*) FROM result").fetchone()[0] == 2
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == 2


def test_case_3_version_change_keeps_then_a_passing_window_overwrites_then_it_skips(store, source):
    save_run(store, run_spec(), [answer([("source", source)], status="too_recent", value=None)])
    moved = save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER),
        [answer([("source", source)], status="too_recent", value=None)],
    )
    assert moved.kept == 1
    kept = store.execute("SELECT * FROM result_superseded").fetchone()
    assert kept["why"] == "check_version" and kept["version"] == STUDY

    window = add_source(store, "upstox_day", "NSE_EQ|INE418L01047", "bbbb", LATER_STILL)
    passed = save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER_STILL),
        [answer([("source", source), ("source", window)], value=3.2)],
    )
    assert (passed.overwritten, passed.kept) == (1, 0)
    assert store.execute("SELECT count(*) FROM result_superseded").fetchone()[0] == 1

    again = save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATEST),
        [answer([("source", source), ("source", window)], value=3.2)],
    )
    assert again.run_id is None and again.skipped == 1


def test_case_4_a_corporate_action_re_pull_keeps_the_prior_answer(store, source):
    first = add_series(store, "NSE_EQ|INE418L01047", AT)
    save_run(store, run_spec(version="1.0.0", origin="app"), [answer([("series", first)])])
    second = add_series(store, "NSE_EQ|INE418L01047", LATER, supersedes=first)
    outcome = save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER),
        [answer([("series", second)], value=2.5)],
    )
    assert outcome.kept == 1
    kept = store.execute("SELECT * FROM result_superseded").fetchone()
    assert kept["why"] == "ca_adjustment" and kept["cause_ref"] == f"series {second}"


def test_case_5_a_restatement_keeps_the_prior_answer(store, source):
    original = add_filing(store, add_source(store, "nse_results_xbrl", "a.xml", "1111"), "2025-09-30")
    save_run(store, run_spec(version="1.0.0", origin="app"), [answer([("filing", original)])])
    revised = add_filing(
        store, add_source(store, "nse_results_xbrl", "b.xml", "2222"), "2025-09-30",
        revision="revised",
    )
    outcome = save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER),
        [answer([("filing", revised)], value=4.0)],
    )
    assert outcome.kept == 1
    kept = store.execute("SELECT * FROM result_superseded").fetchone()
    assert kept["why"] == "restatement" and kept["cause_ref"] == f"filing {revised}"


def test_a_filing_for_another_period_is_not_a_restatement(store, source):
    original = add_filing(store, add_source(store, "nse_results_xbrl", "a.xml", "1111"), "2025-09-30")
    save_run(store, run_spec(version="1.0.0", origin="app"), [answer([("filing", original)])])
    next_quarter = add_filing(
        store, add_source(store, "nse_results_xbrl", "c.xml", "3333"), "2025-12-31"
    )
    outcome = save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER),
        [answer([("filing", next_quarter)], value=4.0)],
    )
    assert (outcome.overwritten, outcome.kept) == (1, 0)


def test_the_run_log_counts_what_it_did_and_history_reads_it_back(store, source):
    save_run(store, run_spec(), [answer([("source", source)], status="too_recent", value=None)])
    save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER),
        [answer([("source", source)], status="too_recent", value=None)],
    )
    latest = read.latest_run(store, 1, "vs_market")
    assert (latest["origin"], latest["n_kept"], latest["version"]) == ("app", 1, "1.0.0")
    history = read.history(store, 1, "vs_market")
    assert [h["run"]["version"] for h in history] == ["1.0.0", STUDY]
    assert history[0]["kept"][0]["why"] == "check_version"
    assert history[0]["kept"][0]["measures"] == {"fwd21_x_nb": [None, None, "too_recent", None]}


def test_a_superseded_corrected_answer_keeps_what_was_corrected_and_why(store, source):
    """NAZARA's P/E, corrected at import, keeps its correction when a recompute supersedes it."""
    correction = Correction(
        name="fwd21_x_nb", action="corrected", as_imported=29.0, corrected=134.4,
        rule="share_count_from_shp/1", why="79.9M implied shares against 370.5M filed",
        source_ref="results-reaction-18-v4/events.csv:812", evidence='{"shp_filing": 7}',
    )
    imported = Answer(
        company_id=1, check_id="vs_market", subject="release/2025-09-30/C",
        measures=[Measure("fwd21_x_nb", value=134.4)], inputs=[("source", source)],
        corrections=[correction],
    )
    save_run(store, run_spec(), [imported])
    recomputed = save_run(
        store, run_spec(version="1.0.0", origin="recomputed", started_at=LATER),
        [answer([("source", source)], value=131.0, subject="release/2025-09-30/C")],
    )
    assert recomputed.kept == 1

    kept = read.history(store, 1, "vs_market")[0]["kept"][0]
    assert kept["version"] == STUDY
    assert kept["corrections"] == [
        {
            "name": "fwd21_x_nb", "action": "corrected", "as_imported": 29.0, "corrected": 134.4,
            "rule": "share_count_from_shp/1", "why": "79.9M implied shares against 370.5M filed",
            "evidence": '{"shp_filing": 7}', "source_ref": "results-reaction-18-v4/events.csv:812",
        }
    ]
    current = store.execute("SELECT result_id FROM result").fetchone()["result_id"]
    assert read.corrections(store, current) == []


def test_a_seed_loaded_again_never_replaces_an_answer_the_app_has_since_written(store, source):
    save_run(store, run_spec(), [answer([("source", source)], value=1.0)])
    save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER),
        [answer([("source", source)], value=2.0)],
    )
    reloaded = save_run(store, run_spec(started_at=LATER_STILL), [answer([("source", source)])])
    assert (reloaded.skipped, reloaded.kept, reloaded.run_id) == (1, 0, None)
    current = store.execute("SELECT version FROM result").fetchone()["version"]
    assert current == "1.0.0"
    assert store.execute("SELECT value FROM measure").fetchone()[0] == 2.0
    assert store.execute("SELECT count(*) FROM result_superseded").fetchone()[0] == 1


def test_a_zero_write_partial_run_records_a_row_with_its_reason(store, source):
    """A new quarter whose filing has no XBRL file: every other subject is a cache hit, so nothing
    is written, but the run is partial and must still show up as the latest run with its reason."""
    save_run(store, run_spec(), [answer([("source", source)])])
    outcome = save_run(
        store, run_spec(started_at=LATER, status="partial", reason="no XBRL file for 2026-12-31"),
        [answer([("source", source)])],
    )
    assert outcome.run_id is not None and outcome.wrote == 0
    assert (outcome.added, outcome.overwritten, outcome.kept) == (0, 0, 0)
    latest = read.latest_run(store, 1, "vs_market")
    assert latest["status"] == "partial"
    assert latest["reason"] == "no XBRL file for 2026-12-31"
    assert latest["started_at"] == LATER


@pytest.mark.parametrize("status, reason", [
    ("cant_run", "no prices for the window"), ("failed", "parser error"),
    ("cant_run", None), ("failed", None),
])
def test_a_zero_write_cant_run_or_failed_run_records_a_row(store, source, status, reason):
    save_run(store, run_spec(), [answer([("source", source)])])
    outcome = save_run(
        store, run_spec(started_at=LATER, status=status, reason=reason),
        [answer([("source", source)])],
    )
    assert outcome.run_id is not None and outcome.wrote == 0
    latest = read.latest_run(store, 1, "vs_market")
    assert (latest["run_id"], latest["status"], latest["reason"]) == (outcome.run_id, status, reason)


def test_a_zero_write_done_run_with_a_reason_adds_no_row(store, source):
    first = save_run(store, run_spec(), [answer([("source", source)])])
    outcome = save_run(
        store, run_spec(started_at=LATER, reason="every subject was a cache hit"),
        [answer([("source", source)])],
    )
    assert outcome.run_id is None and outcome.wrote == 0
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == 1
    latest = read.latest_run(store, 1, "vs_market")
    assert latest["run_id"] == first.run_id and latest["last_checked_at"] == LATER


def test_a_zero_write_done_run_adds_no_row(store, source):
    save_run(store, run_spec(), [answer([("source", source)])])
    before = store.execute("SELECT count(*) FROM check_run").fetchone()[0]
    outcome = save_run(store, run_spec(started_at=LATER), [answer([("source", source)])])
    assert outcome.run_id is None and outcome.wrote == 0
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == before
    assert store.execute("SELECT last_checked_at FROM check_run").fetchone()[0] == LATER


def test_the_latest_run_view_shows_the_new_partial_row_with_history_intact(store, source):
    save_run(store, run_spec(), [answer([("source", source)], status="too_recent", value=None)])
    save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER),
        [answer([("source", source)], status="too_recent", value=None)],
    )
    partial = save_run(
        store, run_spec(version="1.0.0", origin="app", started_at=LATER_STILL, status="partial",
                         reason="no XBRL file for 2026-12-31"),
        [answer([("source", source)], status="too_recent", value=None)],
    )
    assert partial.run_id is not None and partial.wrote == 0

    latest = read.latest_run(store, 1, "vs_market")
    assert latest["run_id"] == partial.run_id
    assert (latest["status"], latest["reason"]) == ("partial", "no XBRL file for 2026-12-31")

    history = read.history(store, 1, "vs_market")
    assert [h["run"]["version"] for h in history] == ["1.0.0", "1.0.0", STUDY]
    assert history[0]["run"]["status"] == "partial"
    assert history[0]["changed"] == [] and history[0]["kept"] == []


def test_an_answer_that_claims_an_input_the_store_has_not_got_is_refused(store):
    with pytest.raises(ValueError):
        save_run(store, run_spec(), [answer([("source", 9999)])])


def test_an_unknown_status_is_refused_rather_than_stored(store, source):
    bad = Answer(
        company_id=1, check_id="vs_market", subject="release/2026-09-30/C", status="missing",
        inputs=[("source", source)],
    )
    with pytest.raises(ValueError):
        save_run(store, run_spec(), [bad])


def test_an_answer_belonging_to_another_company_is_refused(store, source):
    stray = Answer(company_id=2, check_id="vs_market", subject="x", inputs=[("source", source)])
    with pytest.raises(ValueError):
        save_run(store, run_spec(), [stray])


def test_a_failed_run_rolls_back_whole(store, source):
    good = answer([("source", source)])
    bad = Answer(company_id=1, check_id="vs_market", subject="release/2026-12-31/C", status="bogus")
    with pytest.raises(ValueError):
        save_run(store, run_spec(), [good, bad])
    assert store.execute("SELECT count(*) FROM result").fetchone()[0] == 0
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == 0


def test_a_run_may_not_bring_two_answers_for_one_subject(store, source):
    with pytest.raises(ValueError, match="one subject has one answer"):
        save_run(store, run_spec(), [answer([("source", source)]), answer([("source", source)])])
    assert store.execute("SELECT count(*) FROM result").fetchone()[0] == 0


def test_an_answer_may_not_report_one_measure_twice(store, source):
    twice = Answer(
        company_id=1, check_id="vs_market", subject="release/2026-09-30/C",
        measures=[Measure("fwd21_x_nb", value=1.0), Measure("fwd21_x_nb", value=2.0)],
        inputs=[("source", source)],
    )
    with pytest.raises(ValueError, match="twice"):
        save_run(store, run_spec(), [twice])
