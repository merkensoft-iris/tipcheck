"""One company's step-5 run, through the store's save routine."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime

import pytest

from xbrltest import AUBANK, FIXTURES, NAZARA, NOW, RELEASES, Closes, Direction, filing_id, locator
from xbrltest import data_dir, no_network, xbrl_store  # noqa: F401  (pytest fixtures)
from tipcheckstore.save import Answer, Measure, RunSpec, save_run
from tipcheckxbrl.prices import NO_PRICES_WHY, StorePrices
from tipcheckxbrl.__main__ import main
from tipcheckxbrl.fetch import EXIT_MARKET_HOURS
from tipcheckrecompute.answers import VERSION as STEP1_VERSION
from tipcheckrecompute.run import recompute_results_direction
from tipcheckxbrl.run import BALANCE_SHEET_VERSION, IST, ORIGIN, STUDY_ID, VERSION, VERSIONS, Label, StoredStep1, recompute_company

SEP_2025 = "release/2025-09-30/C"


def _answer(xbrl_store, company_id: int, check: str, subject: str):
    row = xbrl_store.execute(
        "SELECT * FROM result WHERE company_id = ? AND check_id = ? AND subject = ?",
        (company_id, check, subject),
    ).fetchone()
    if row is None:
        return None, {}
    rows = xbrl_store.execute("SELECT * FROM measure WHERE result_id = ?", (row["result_id"],))
    measures = {m["name"]: m for m in rows}
    return row, measures


def _latest_run(xbrl_store, company_id: int, check: str):
    return xbrl_store.execute(
        "SELECT * FROM latest_run WHERE company_id = ? AND check_id = ?", (company_id, check)
    ).fetchone()


def _listed_without_file(xbrl_store, company_id: int, period_end: str, basis: str) -> None:
    """Mark a release as NSE listed it with no XBRL file: a permanent gap, not a pending fetch."""
    with xbrl_store:
        xbrl_store.execute(
            "UPDATE source SET outcome = 'absent', detail = 'the release was listed with no XBRL file'"
            " WHERE source_id = (SELECT source_id FROM filing WHERE filing_id = ?)",
            (filing_id(xbrl_store, company_id, period_end, basis),))


NAZARA_CLOSES = {"2025-11-12": ("2025-11-11", 256.4), "2025-08-12": ("2025-08-11", 1401.5),
                 "2025-05-26": ("2025-05-23", 1306.3), "2025-02-14": ("2025-02-13", 926.2)}
UNFETCHED = "the XBRL file has not been fetched yet"


def test_the_balance_sheet_is_recomputed_and_labelled(xbrl_store, data_dir):
    report = recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    row, m = _answer(xbrl_store, NAZARA, "balance_sheet", SEP_2025)
    assert row["version"] == BALANCE_SHEET_VERSION
    assert m["de"]["value"] == pytest.approx(0.02443815289614433)
    run = _latest_run(xbrl_store, NAZARA, "balance_sheet")
    assert (run["origin"], run["study_id"], run["version"]) == (ORIGIN, STUDY_ID, BALANCE_SHEET_VERSION)
    assert (run["origin"], run["study_id"], run["version"]) == ("recomputed", "recompute:v3v4", "recompute-v3v4/3")
    # 2024-06-30 is listed but its file was never fetched: not written, and the run says so
    assert run["status"] == "partial"
    assert "1 of 6 releases not answered: 1 the XBRL file has not been fetched yet" == run["reason"]
    assert report.not_answered["balance_sheet"] == [("release/2024-06-30/C", "the XBRL file has not been fetched yet")]
    assert _answer(xbrl_store, NAZARA, "balance_sheet", "release/2024-06-30/C")[0] is None
    assert dict(xbrl_store.execute("SELECT check_id, version FROM check_def")) == VERSIONS


def test_a_release_listed_with_no_file_is_not_written(xbrl_store, data_dir):
    report = recompute_company(xbrl_store, AUBANK, data_dir, now=lambda: NOW)
    assert ("release/2025-12-31/S", "the release was listed with no XBRL file") in report.not_answered["balance_sheet"]
    _, m = _answer(xbrl_store, AUBANK, "balance_sheet", "release/2025-09-30/S")
    assert m["de"]["status"] == "not_applicable"


def test_every_file_read_is_an_input_with_its_sha256(xbrl_store, data_dir):
    recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    row, _ = _answer(xbrl_store, NAZARA, "balance_sheet", SEP_2025)
    inputs = {(r["kind"], r["ref"]) for r in xbrl_store.execute(
        "SELECT kind, ref FROM result_input WHERE result_id = ?", (row["result_id"],))}
    assert ("filing", filing_id(xbrl_store, NAZARA, "2025-09-30", "C")) in inputs
    assert ("filing", filing_id(xbrl_store, NAZARA, "2024-09-30", "C")) in inputs
    sources = xbrl_store.execute(
        "SELECT locator, sha256, detail FROM source WHERE source_id IN (%s)"
        % ",".join(str(ref) for kind, ref in inputs if kind == "source")).fetchall()
    assert {s["locator"] for s in sources} == {
        locator(NAZARA, "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml"),
        locator(NAZARA, "INDAS_116761_1315191_15112024045205.xml"),
    }
    assert all(len(s["sha256"]) == 64 for s in sources)


def test_a_second_run_with_nothing_new_writes_nothing(xbrl_store, data_dir):
    recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    results = xbrl_store.execute("SELECT count(*) FROM result").fetchone()[0]
    again = recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: "2026-12-30T22:00:00+05:30")
    outcome = again.outcomes["balance_sheet"]
    assert (outcome.added, outcome.overwritten, outcome.kept, outcome.skipped) == (0, 0, 0, 5)
    assert xbrl_store.execute("SELECT count(*) FROM result").fetchone()[0] == results
    # One release's file is not fetched, so the run is partial and the store still records it.
    run = xbrl_store.execute("SELECT * FROM check_run WHERE run_id = ?", (outcome.run_id,)).fetchone()
    assert (run["status"], run["n_added"], run["n_overwritten"], run["n_kept"]) == ("partial", 0, 0, 0)


def test_fetching_a_missing_file_changes_the_answer_that_needed_it(xbrl_store, data_dir):
    sep_2025 = data_dir / locator(NAZARA, "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml")
    moved = data_dir / "held"
    shutil.move(sep_2025, moved)
    recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    # Without its file, Sep-2025's own answer cannot be written.
    assert _answer(xbrl_store, NAZARA, "balance_sheet", SEP_2025)[0] is None
    shutil.move(moved, sep_2025)
    report = recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: "2026-12-30T22:00:00+05:30")
    assert report.outcomes["balance_sheet"].added == 1
    assert _answer(xbrl_store, NAZARA, "balance_sheet", SEP_2025)[1]["de"]["value"] == pytest.approx(0.0244381528)


def test_the_studys_answer_is_kept_in_the_trail(xbrl_store, data_dir):
    with xbrl_store:
        xbrl_store.execute("INSERT INTO check_def (check_id, version, title) VALUES ('balance_sheet', 'study:v4', 'x')")
    save_run(xbrl_store, RunSpec(NAZARA, "balance_sheet", "study:v4", "study_import", "2026-12-14T00:00:00+05:30",
                            study_id="results-reaction-18-v4-forward"),
             [Answer(NAZARA, "balance_sheet", SEP_2025, "2025-09-30", measures=(Measure("de", value=0.0244),))])
    recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    kept = xbrl_store.execute("SELECT * FROM result_superseded").fetchone()
    assert (kept["why"], kept["version"]) == ("check_version", "study:v4")
    assert json.loads(kept["measures"])["de"][0] == 0.0244


def test_without_prices_no_valuation_is_written_and_the_report_says_why(xbrl_store, data_dir):
    report = recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    outcome = report.outcomes["valuation"]
    assert (outcome.added, outcome.overwritten, outcome.kept) == (0, 0, 0)
    run = xbrl_store.execute("SELECT * FROM check_run WHERE run_id = ?", (outcome.run_id,)).fetchone()
    assert run["status"] == "cant_run" and NO_PRICES_WHY in run["reason"]
    assert report.answered["valuation"] == 0
    assert (SEP_2025, NO_PRICES_WHY) in report.not_answered["valuation"]
    assert _answer(xbrl_store, NAZARA, "valuation", SEP_2025)[0] is None


def test_with_a_close_the_valuation_is_priced_on_the_shareholding_count(xbrl_store, data_dir):
    with xbrl_store:
        series = xbrl_store.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
            " VALUES ('NSE_EQ|INE418L01047', 'upstox', 'vendor_adjusted', ?)", (NOW,)).lastrowid
    closes = Closes(NAZARA_CLOSES, series)
    recompute_company(xbrl_store, NAZARA, data_dir, prices=closes, now=lambda: NOW)
    row, m = _answer(xbrl_store, NAZARA, "valuation", SEP_2025)
    assert m["pe"]["value"] == pytest.approx(134.45, abs=0.01)
    assert m["shares"]["value"] == 370465024.0
    assert m["price_date"]["text"] == "2025-11-11"
    inputs = {(r["kind"], r["ref"]) for r in xbrl_store.execute(
        "SELECT kind, ref FROM result_input WHERE result_id = ?", (row["result_id"],))}
    assert ("series", series) in inputs
    # P/E against its own history needs two earlier P/Es. Sep-2025 has one (Jun-2025's).
    assert (m["pe_vs_own_median"]["status"], m["pe_vs_own_median"]["reason"]) == (
        "not_measured", "fewer than 2 earlier P/Es")


def test_a_valuation_reading_an_unfetched_quarter_is_not_written(xbrl_store, data_dir):
    # Mar-2025's trailing year reaches back to Jun-2024, whose file was never fetched.
    report = recompute_company(xbrl_store, NAZARA, data_dir, prices=Closes(NAZARA_CLOSES), now=lambda: NOW)
    why = f"a filing it reads is unavailable: {UNFETCHED}"
    assert ("release/2025-03-31/C", why) in report.not_answered["valuation"]
    assert _answer(xbrl_store, NAZARA, "valuation", "release/2025-03-31/C")[0] is None
    assert _latest_run(xbrl_store, NAZARA, "valuation")["status"] == "partial"


def test_a_valuation_reading_an_unfetched_balance_sheet_is_not_written(xbrl_store, data_dir):
    (data_dir / locator(NAZARA, "INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml")).unlink()
    report = recompute_company(xbrl_store, NAZARA, data_dir, prices=Closes(NAZARA_CLOSES), now=lambda: NOW)
    # Jun-2025 reads Mar-2025's balance sheet (and its quarter), whose file is not in the data folder.
    why = f"a filing it reads is unavailable: {UNFETCHED}"
    assert ("release/2025-06-30/C", why) in report.not_answered["valuation"]
    assert _answer(xbrl_store, NAZARA, "valuation", "release/2025-06-30/C")[0] is None


def test_a_valuation_over_a_quarter_never_filed_is_written_with_the_gap(xbrl_store, data_dir):
    _listed_without_file(xbrl_store, NAZARA, "2024-06-30", "C")
    report = recompute_company(xbrl_store, NAZARA, data_dir, prices=Closes(NAZARA_CLOSES), now=lambda: NOW)
    _, mar = _answer(xbrl_store, NAZARA, "valuation", "release/2025-03-31/C")
    # The Mar-2025 release is priced on 23 May 2025, on the 31 Mar 2025 filing's count.
    assert mar["shares"]["value"] == 87616256.0
    assert mar["pe"]["status"] == "not_in_filing"
    assert mar["pe"]["reason"] == "a quarter of the trailing twelve months: the release was listed with no XBRL file"
    # Dec-2024's close predates every shareholding filing in this store: not written, and said why.
    assert ("release/2024-12-31/C", "no shareholding filing as of 2025-02-13 reports a share count") \
        in report.not_answered["valuation"]


def test_without_step_1_the_signs_wait_and_results_quality_is_not_written(xbrl_store, data_dir):
    report = recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    assert "results_quality" in report.waiting
    assert _latest_run(xbrl_store, NAZARA, "results_quality") is None


def test_with_step_1_one_answer_holds_both_steps(xbrl_store, data_dir):
    step1 = Direction({"2025-09-30": "down", "2025-06-30": None})
    report = recompute_company(xbrl_store, NAZARA, data_dir, step1=step1, now=lambda: NOW)
    row, m = _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)
    assert row["code"] == "down"
    assert m["direction"]["text"] == "down"
    assert m["signs_list"]["text"] == "margin up; exceptional loss"
    assert m["signs_against"]["value"] == 2.0
    # step 1 did not answer the other releases: not written, and said so
    assert ("release/2025-03-31/C", "step 1 did not answer this release") in report.not_answered["results_quality"]
    run = _latest_run(xbrl_store, NAZARA, "results_quality")
    assert run["status"] == "partial" and run["origin"] == "recomputed"


def test_one_check_can_be_written_alone_under_another_label_and_from_a_date(xbrl_store, data_dir):
    with xbrl_store:
        xbrl_store.execute("INSERT INTO check_def (check_id, version, title) VALUES ('results_quality', 'app/1', 'x')")
    step1 = Direction({"2025-09-30": "down", "2025-06-30": None, "2024-09-30": "up"})
    label = Label(origin="app", study_id=None, versions={"results_quality": "app/1"})
    report = recompute_company(xbrl_store, NAZARA, data_dir, step1=step1, now=lambda: NOW,
                               checks=("results_quality",), label=label, since="2025-01-01")
    assert list(report.outcomes) == ["results_quality"]
    assert _latest_run(xbrl_store, NAZARA, "balance_sheet") is None and _latest_run(xbrl_store, NAZARA, "valuation") is None
    run = _latest_run(xbrl_store, NAZARA, "results_quality")
    assert (run["origin"], run["version"], run["study_id"]) == ("app", "app/1", None)
    row, m = _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)
    assert row["version"] == "app/1" and m["signs_list"]["text"] == "margin up; exceptional loss"
    # Before `since`: not answered and not listed, though the year-earlier filing was still read.
    assert _answer(xbrl_store, NAZARA, "results_quality", "release/2024-09-30/C")[0] is None
    assert all(subject >= "release/2025" for subject, _ in report.not_answered["results_quality"])


def test_signs_over_an_unfetched_year_earlier_filing_are_not_written(xbrl_store, data_dir):
    # Jun-2025's year-earlier quarter is Jun-2024, whose file was never fetched.
    report = recompute_company(xbrl_store, NAZARA, data_dir, step1=Direction({"2025-06-30": "up"}), now=lambda: NOW)
    why = f"an earlier filing is unavailable: {UNFETCHED}"
    assert ("release/2025-06-30/C", why) in report.not_answered["results_quality"]
    assert _answer(xbrl_store, NAZARA, "results_quality", "release/2025-06-30/C")[0] is None


def test_signs_over_an_unfetched_six_months_earlier_filing_are_not_written(xbrl_store, data_dir):
    # Sep-2025's balance sheet six months earlier is Mar-2025's.
    (data_dir / locator(NAZARA, "INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml")).unlink()
    report = recompute_company(xbrl_store, NAZARA, data_dir, step1=Direction({"2025-09-30": "down"}), now=lambda: NOW)
    assert (SEP_2025, f"an earlier filing is unavailable: {UNFETCHED}") in report.not_answered["results_quality"]
    assert _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)[0] is None


def test_a_404_from_the_archive_is_a_permanent_gap_and_the_release_is_written(xbrl_store, data_dir):
    name = "INDAS_112296_1226476_14082024062039.xml"
    detail = f"404 from NSE's archive: https://nsearchives.nseindia.in/corporate/xbrl/{name}"
    with xbrl_store:
        xbrl_store.execute(
            "INSERT INTO source (kind, locator, fetched_at, outcome, detail)"
            " VALUES ('nse_results_xbrl', ?, '2026-12-20T00:00:00+05:30', 'absent', ?)",
            (locator(NAZARA, name), detail))
    report = recompute_company(xbrl_store, NAZARA, data_dir, prices=Closes(NAZARA_CLOSES),
                               step1=Direction({"2025-06-30": "up"}), now=lambda: NOW)
    # Jun-2024's fetch answered 404: Jun-2025's year-earlier filing and Mar-2025's trailing quarter.
    _, jun = _answer(xbrl_store, NAZARA, "results_quality", "release/2025-06-30/C")
    assert (jun["margin_change"]["status"], jun["margin_change"]["reason"]) == (
        "not_in_filing", f"the same quarter a year earlier: {detail}")
    _, mar = _answer(xbrl_store, NAZARA, "valuation", "release/2025-03-31/C")
    assert (mar["pe"]["status"], mar["pe"]["reason"]) == (
        "not_in_filing", f"a quarter of the trailing twelve months: {detail}")
    assert ("release/2024-06-30/C", detail) in report.not_answered["balance_sheet"]


def test_signs_over_a_year_earlier_release_never_filed_are_written_with_the_gap(xbrl_store, data_dir):
    _listed_without_file(xbrl_store, NAZARA, "2024-06-30", "C")
    recompute_company(xbrl_store, NAZARA, data_dir, step1=Direction({"2025-06-30": None}), now=lambda: NOW)
    _, unjudged = _answer(xbrl_store, NAZARA, "results_quality", "release/2025-06-30/C")
    assert unjudged["signs_against"]["status"] == "not_applicable"
    assert unjudged["margin_change"]["status"] == "not_in_filing"


def test_the_fixture_files_are_the_ones_the_readme_lists():
    readme = (FIXTURES / "README.md").read_text()
    listed = set(re.findall(r"^\| `([^`]+\.xml)` \|", readme, re.M))
    hashes = dict((name, sha) for sha, name in re.findall(r"^([0-9a-f]{64})  (\S+\.xml)$", readme, re.M))
    root = FIXTURES / "raw" / "nse" / "results-xbrl"
    on_disk = {path.relative_to(root).as_posix(): path for path in root.rglob("*.xml")}
    assert listed == set(on_disk) == set(hashes)
    assert {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in on_disk.items()} == hashes


def test_a_balance_sheet_whose_filing_is_a_gap_is_not_written(xbrl_store, data_dir):
    (data_dir / locator(NAZARA, "INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml")).unlink()
    report = recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW)
    # Jun-2025 reads Mar-2025's balance sheet, whose file is not in the data folder.
    why = "the balance-sheet filing is unavailable: the XBRL file has not been fetched yet"
    assert ("release/2025-06-30/C", why) in report.not_answered["balance_sheet"]
    assert _answer(xbrl_store, NAZARA, "balance_sheet", "release/2025-06-30/C")[0] is None
    assert _answer(xbrl_store, NAZARA, "balance_sheet", SEP_2025)[0] is not None
    run = _latest_run(xbrl_store, NAZARA, "balance_sheet")
    assert run["status"] == "partial"
    assert run["reason"] == f"3 of 6 releases not answered: 2 the XBRL file has not been fetched yet; 1 {why}"


def test_own_history_p_e_is_kept_per_basis(xbrl_store, data_dir):
    # NAZARA also files standalone (the consolidated bytes stand in for them here).
    with xbrl_store:
        for period_end, _, _, broadcast, name in RELEASES[NAZARA][1:]:
            source_id = xbrl_store.execute(
                "INSERT INTO source (kind, locator, published_at, fetched_at, outcome, detail)"
                " VALUES ('nse_results_xbrl', ?, ?, '2026-12-14T00:00:01+05:30', 'content', 'standalone')",
                (locator(NAZARA, name), broadcast)).lastrowid
            xbrl_store.execute(
                "INSERT INTO filing (company_id, kind, period_end, period_months, basis, xbrl_format,"
                " broadcast_at, source_id) VALUES (?, 'results', ?, 3, 'S', 'indas', ?, ?)",
                (NAZARA, period_end, broadcast, source_id))
    closes = Closes({"2025-11-12": ("2025-11-11", 256.4), "2025-08-12": ("2025-08-11", 1401.5),
                     "2025-05-26": ("2025-05-23", 1306.3)})
    recompute_company(xbrl_store, NAZARA, data_dir, prices=closes, now=lambda: NOW)
    for basis in ("C", "S"):
        row, m = _answer(xbrl_store, NAZARA, "valuation", f"release/2025-09-30/{basis}")
        assert m["pe"]["status"] == "ok"
        # one earlier P/E on each basis (Jun-2025's), never the other basis's
        assert (m["pe_vs_own_median"]["status"], m["pe_vs_own_median"]["reason"]) == (
            "not_measured", "fewer than 2 earlier P/Es")
        other = "S" if basis == "C" else "C"
        inputs = {(r["kind"], r["ref"]) for r in xbrl_store.execute(
            "SELECT kind, ref FROM result_input WHERE result_id = ?", (row["result_id"],))}
        assert ("filing", filing_id(xbrl_store, NAZARA, "2025-06-30", other)) not in inputs
        assert ("filing", filing_id(xbrl_store, NAZARA, "2025-06-30", basis)) in inputs


@pytest.mark.parametrize("when", [datetime(2026, 12, 29, 8, 0, tzinfo=IST), datetime(2026, 12, 29, 16, 29, tzinfo=IST)])
def test_run_all_refuses_in_the_hosts_quiet_hours(xbrl_store, data_dir, tmp_path, when):
    argv = ["run", "--db", str(tmp_path / "tipcheck.sqlite"), "--data-dir", str(data_dir), "--all"]
    assert main(argv, clock=lambda: when) == EXIT_MARKET_HOURS
    assert xbrl_store.execute("SELECT count(*) FROM check_run").fetchone()[0] == 0


def test_run_all_stops_before_the_next_company_once_quiet_hours_begin(xbrl_store, data_dir, tmp_path):
    times = iter([datetime(2026, 12, 29, 7, 59, tzinfo=IST), datetime(2026, 12, 29, 8, 0, tzinfo=IST)])
    argv = ["run", "--db", str(tmp_path / "tipcheck.sqlite"), "--data-dir", str(data_dir), "--all"]
    assert main(argv, clock=lambda: next(times)) == EXIT_MARKET_HOURS
    # AUBANK (first by name) ran before 08:00 and keeps its runs; NAZARA was never started.
    done = {r["company_id"] for r in xbrl_store.execute("SELECT DISTINCT company_id FROM check_run")}
    assert done == {AUBANK}


def test_run_all_runs_after_1630(xbrl_store, data_dir, tmp_path):
    argv = ["run", "--db", str(tmp_path / "tipcheck.sqlite"), "--data-dir", str(data_dir), "--all"]
    assert main(argv, clock=lambda: datetime(2026, 12, 29, 16, 30, tzinfo=IST)) == 0
    assert xbrl_store.execute("SELECT count(*) FROM check_run").fetchone()[0] > 0


def test_store_prices_pair_an_adjusted_close_with_the_carried_count(xbrl_store, data_dir):
    with xbrl_store:
        xbrl_store.execute("INSERT INTO company_alias (company_id, kind, value, valid_from)"
                      " VALUES (?, 'isin', 'INE418L01047', '2025-11-12')", (NAZARA,))
        series = xbrl_store.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
            " VALUES ('NSE_EQ|INE418L01047', 'upstox', 'vendor_adjusted', '2026-12-29T21:00:00+05:30')"
        ).lastrowid
        # Upstox's adjusted closes: the traded close divided by 4 before the x4 of 26 Sep 2025
        xbrl_store.executemany(
            "INSERT INTO price_bar (series_id, session_date, close) VALUES (?,?,?)",
            [(series, "2025-05-23", 1306.3 / 4), (series, "2025-11-11", 256.4)],
        )
    _listed_without_file(xbrl_store, NAZARA, "2024-06-30", "C")
    recompute_company(xbrl_store, NAZARA, data_dir, prices=StorePrices(xbrl_store), now=lambda: NOW)
    _, mar = _answer(xbrl_store, NAZARA, "valuation", "release/2025-03-31/C")
    assert mar["shares"]["value"] == 87616256.0 * 4
    assert mar["market_value"]["value"] == pytest.approx(1306.3 * 87616256.0)   # the traded close x the count then
    _, sep = _answer(xbrl_store, NAZARA, "valuation", SEP_2025)
    assert sep["pe"]["value"] == pytest.approx(134.45, abs=0.01)


def test_store_prices_take_the_last_close_across_an_isin_change(xbrl_store):
    # The seed's two NAZARA ISINs: the old one listed to 12 Aug 2025, the new one from 12 Nov 2025.
    with xbrl_store:
        xbrl_store.executemany(
            "INSERT INTO company_alias (company_id, kind, value, valid_from, valid_to) VALUES (?, 'isin', ?, ?, ?)",
            [(NAZARA, "INE418L01021", "2022-09-09", "2025-08-12"), (NAZARA, "INE418L01047", "2025-11-12", None)])
        old, new = (xbrl_store.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
            " VALUES (?, 'upstox', 'raw', ?)", (f"NSE_EQ|{isin}", NOW)).lastrowid
            for isin in ("INE418L01021", "INE418L01047"))
        xbrl_store.executemany(
            "INSERT INTO price_bar (series_id, session_date, close) VALUES (?,?,?)",
            [(old, "2025-05-23", 1306.3), (old, "2025-08-11", 1401.5), (new, "2025-11-11", 256.4)])
    price = StorePrices(xbrl_store).close_before(NAZARA, "2025-11-12")
    assert (price.session_date, price.close, price.series_id) == ("2025-11-11", 256.4, new)


def test_step_1_saved_first_is_merged_with_the_signs(xbrl_store, data_dir):
    # A step-1 run (T6's) saves its answer for the release first, under the same version.
    with xbrl_store:
        xbrl_store.execute(
            "INSERT OR IGNORE INTO check_def (check_id, version, title) VALUES ('results_quality', ?, 'x')",
            (STEP1_VERSION,))
    sep = filing_id(xbrl_store, NAZARA, "2025-09-30", "C")
    save_run(xbrl_store, RunSpec(NAZARA, "results_quality", STEP1_VERSION, "recomputed", NOW, study_id=STUDY_ID),
             [Answer(NAZARA, "results_quality", SEP_2025, "2025-09-30", code="down",
                     measures=(Measure("direction", text="down"), Measure("profit_change", value=-308.9)),
                     inputs=(("filing", sep),))])
    report = recompute_company(
        xbrl_store, NAZARA, data_dir, step1=StoredStep1(), now=lambda: "2026-12-29T23:00:00+05:30")
    assert report.outcomes["results_quality"].overwritten == 1
    row, m = _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)
    assert row["code"] == "down"
    assert m["profit_change"]["value"] == -308.9
    assert m["signs_list"]["text"] == "margin up; exceptional loss"
    # releases step 1 did not answer are not written by this step either
    assert ("release/2025-03-31/C", "step 1 did not answer this release") in report.not_answered["results_quality"]
    # run again: step 1's part is read back without step 5's measures, and nothing changes
    again = recompute_company(
        xbrl_store, NAZARA, data_dir, step1=StoredStep1(), now=lambda: "2026-12-30T23:00:00+05:30")
    outcome = again.outcomes["results_quality"]
    assert (outcome.added, outcome.overwritten, outcome.kept) == (0, 0, 0)
    signs = _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)[1]["signs_list"]
    assert signs["text"] == "margin up; exceptional loss"


# period end, revenue and profit of NAZARA's fixture filings, in rupees, as financials.csv has them
NAZARA_FIGURES = (
    ("30-SEP-2024", 3189400000.0, 162400000.0), ("31-DEC-2024", 5346900000.0, 136800000.0),
    ("31-MAR-2025", 5202000000.0, 40700000.0), ("30-JUN-2025", 4987700000.0, 513400000.0),
    ("30-SEP-2025", 5264600000.0, -339300000.0),
)


def _step_1(conn, tmp_path):
    """The step-1 run itself, over NAZARA's own figures."""
    path = tmp_path / "financials.csv"
    path.write_text(
        "symbol,source,period_end,cons,kind,audited,broadcast,xbrl,file,eps,revenue,profit,board,quarter_context\n"
        + "".join(f"NAZARA,integrated,{end},Consolidated,Original,Un-Audited,,https://x/{end},{end}.xml,1,"
                  f"{revenue},{profit},,yes\n" for end, revenue, profit in NAZARA_FIGURES))
    return recompute_results_direction(conn, path, NOW)


def _step_5_stored(data_dir, tmp_path):
    return main(["run", "--db", str(tmp_path / "tipcheck.sqlite"), "--data-dir", str(data_dir),
                 "--symbol", "NAZARA", "--step1", "stored"])


def test_step_5_finds_and_merges_what_the_step_1_run_saved(xbrl_store, data_dir, tmp_path):
    _step_1(xbrl_store, tmp_path)
    assert _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)[0]["version"] == STEP1_VERSION
    assert _step_5_stored(data_dir, tmp_path) == 0
    row, m = _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)
    assert (row["version"], row["code"]) == (VERSIONS["results_quality"], "down")
    assert m["profit_change"]["value"] == pytest.approx(-308.93, abs=0.01)
    assert m["signs_list"]["text"] == "margin up; exceptional loss"
    # One version of the check: the merged answer replaces step 1's in place, not as a new version.
    run = _latest_run(xbrl_store, NAZARA, "results_quality")
    assert (run["n_overwritten"], run["n_kept"]) == (3, 0)
    assert _answer(xbrl_store, NAZARA, "balance_sheet", SEP_2025)[0]["version"] == BALANCE_SHEET_VERSION


def test_a_release_step_1_withdrew_gives_step_5_no_direction_and_no_figures(xbrl_store, data_dir, tmp_path):
    # Both steps answered it; then the store learns that the filing is a half-year.
    _step_1(xbrl_store, tmp_path)
    _step_5_stored(data_dir, tmp_path)
    assert "margin" in _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)[1]
    sep = filing_id(xbrl_store, NAZARA, "2025-09-30", "C")
    with xbrl_store:
        xbrl_store.execute("UPDATE filing SET period_months = 6 WHERE filing_id = ?", (sep,))
    assert _step_1(xbrl_store, tmp_path).withdrawn == 1
    assert _answer(xbrl_store, NAZARA, "results_quality", SEP_2025)[1] == {}

    part = StoredStep1().part(xbrl_store, NAZARA, "2025-09-30", "C")
    assert (part.direction, part.code, part.measures) == (None, None, ())
    assert (part.status, part.reason) == ("not_in_filing", "this filing gives only half-year figures")
