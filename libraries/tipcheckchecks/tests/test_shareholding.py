"""Shareholding and pledges, live: the fetch from NSE's archive, each file read with step 6's read,
step 6 over the quarter ends from 2018 written as the app's, the share count the valuation reads,
and what the screen is told when something stops it."""

from __future__ import annotations

import json
import shutil
import sqlite3

from checkstest import FIXTURES, NOW, FakeNse, NotFound, Refused, company, evening, needs_seed, working_hours
from checkstest import data_dir, no_network, nse, seeded_template, store  # noqa: F401  (pytest fixtures)
from tipcheckchecks import Context, registered, run_checks
from tipcheckchecks.runner import ensure_definition
from tipcheckchecks.checks.shareholding import FETCH_SINCE, SINCE, VERSION, unlisted_quarters
from tipcheckstore import read
from tipcheckxbrl.shares import share_count

pytestmark = needs_seed

READ = ("shp/2024-09-30", "shp/2025-06-30", "shp/2026-06-30", "shp/2026-09-30")
"""NAZARA's quarter ends whose files are among the fixtures, so the ones a run over them can answer."""
SEPT_2026 = "SHP_1743114_21102026050339_WEB.xml"


def _run(store, data_dir, nse, symbol="NAZARA", **kw):
    kw.setdefault("clock", evening)
    return run_checks(store, company(store, symbol), data_dir, checks=[registered()["shareholding"]],
                      now=lambda: NOW, nse=nse, nse_cli=nse, **kw)


def _answers(store, company_id):
    return {a["result"]["subject"]: a for a in read.answers(store, company_id, "shareholding")}


def test_it_fetches_every_listed_filing_since_late_2017_from_the_archive_alone(store, data_dir, nse):
    _run(store, data_dir, nse)
    # NAZARA filed from 2021: all 38 of its shareholding files, quarter ends and the rest, once each.
    assert len(nse.asked) == 38 and len(set(nse.asked)) == 38
    assert all(url.startswith("https://nsearchives.nseindia.in/corporate/xbrl/SHP_") for url in nse.urls)  # never /api/
    assert (data_dir / "raw/nse/shp-xbrl/NAZARA" / SEPT_2026).is_file()
    source = store.execute(
        "SELECT kind, sha256, outcome, detail FROM source WHERE locator = ? AND fetched_at = ?",
        (f"raw/nse/shp-xbrl/NAZARA/{SEPT_2026}", NOW)).fetchone()
    assert (source["kind"], source["outcome"]) == ("nse_shp_xbrl", "content") and len(source["sha256"]) == 64
    assert source["detail"] == f"https://nsearchives.nseindia.in/corporate/xbrl/{SEPT_2026}"
    nse.asked.clear()
    _run(store, data_dir, nse)
    fetched = len([p for root in FIXTURES for p in root.rglob("NAZARA/SHP_*.xml")])
    assert len(nse.asked) == 38 - fetched  # what was fetched is not asked again; the failures are


def test_step_6_answers_each_quarter_read_as_the_app(store, data_dir, nse):
    progress = _run(store, data_dir, nse)
    nazara = company(store, "NAZARA")
    (step,) = progress.snapshot()["steps"]
    assert step["state"] == "partial" and step["added"] == len(READ)
    answers = _answers(store, nazara)
    assert sorted(answers) == list(READ)

    # NAZARA, Jul-Sep 2026: promoters 33.98%, 87.7% of theirs encumbered, 29.8% of all shares
    # (design-report.md:496; Phase 1 screen 6).
    sept = answers["shp/2026-09-30"]
    assert sept["result"]["version"] == VERSION
    m = sept["measures"]
    assert round(m["promoter_pct"]["value"], 2) == 33.98
    assert round(m["encumbered_pct_of_promoter"]["value"], 1) == 87.7
    assert round(m["encumbered_pct_of_all"]["value"], 1) == 29.8
    assert round(m["promoter_change"]["value"], 2) == -0.27  # on Apr-Jun 2026's revised filing
    # Jun 2025 declared no promoter share encumbered: a reported zero, not a missing number.
    assert answers["shp/2025-06-30"]["measures"]["encumbered_pct_of_promoter"]["value"] == 0.0

    # Each answer names the file it was read from, and the one it is compared with.
    inputs = {(row["kind"], row["locator"]) for row in read.lineage(store, sept["result"]["result_id"])}
    assert ("source", f"raw/nse/shp-xbrl/NAZARA/{SEPT_2026}") in inputs
    assert ("source", "raw/nse/shp-xbrl/NAZARA/SHP_1724573_16092026032612_WEB.xml") in inputs

    run = read.latest_run(store, nazara, "shareholding")
    assert (run["origin"], run["version"], run["study_id"], run["status"]) == ("app", VERSION, None, "partial")
    params = json.loads(store.execute(
        "SELECT params FROM check_def WHERE check_id = 'shareholding' AND version = ?", (VERSION,)).fetchone()["params"])
    assert (params["since"], params["fetch_since"], params["step6"]["method"]) == (SINCE, FETCH_SINCE, "recompute-v3v4/1")


def test_a_quarter_it_cannot_read_yet_is_not_written_and_is_counted(store, data_dir, nse):
    progress = _run(store, data_dir, nse)
    step = progress.snapshot()["steps"][0]
    left = 23 - len(READ)
    assert step["said"] == (f"{len(READ)} of 23 quarter ends since 2018 read. {left} were not. "
                            "4 of 38 filings fetched from NSE. 34 could not be fetched this time; the next run asks again.")
    assert step["reason"] == f"{left} quarters not answered: {left} the fetch failed; the next run asks again"


def test_every_file_agrees_with_the_row_the_seed_loaded_for_it(store, data_dir, nse):
    """The read is v5's own: over NAZARA's fixture files it gives back every row the study wrote."""
    progress = _run(store, data_dir, nse)
    assert "differ from their file" not in progress.snapshot()["steps"][0]["said"]


def test_a_filing_the_study_could_not_read_is_filled_and_its_share_count_is_the_valuations(store, data_dir, nse):
    """As if the study had had no file for NAZARA's revised Apr-Jun 2026 filing (53 filings are so): the
    row is filled from the file, the quarter is answered, and the valuation's share count reads it."""
    nazara = company(store, "NAZARA")
    filing_id = store.execute(
        "SELECT filing_id FROM filing f JOIN source s USING (source_id) WHERE s.locator LIKE ?",
        ("%/SHP_1724573_16092026032612_WEB.xml",)).fetchone()[0]
    store.execute(
        "UPDATE shareholding SET as_of = NULL, total_shares = NULL, promoter_shares = NULL, enc_status = 'no_file',"
        " enc_shares = NULL, pledge_shares = NULL WHERE filing_id = ?", (filing_id,))
    store.commit()
    assert share_count(store, nazara, "2026-07-15").filing_id != filing_id

    progress = _run(store, data_dir, nse)
    assert "1 filings the studies could not read were read from their files." in progress.snapshot()["steps"][0]["said"]
    row = store.execute("SELECT * FROM shareholding WHERE filing_id = ?", (filing_id,)).fetchone()
    assert (row["as_of"], row["total_shares"], row["enc_status"]) == ("2026-06-30", 370465024.0, "number")
    assert round(_answers(store, nazara)["shp/2026-06-30"]["measures"]["encumbered_pct_of_promoter"]["value"], 1) == 89.6

    # The valuation's share count (`share_count_from_shp/1`, `tipcheckxbrl.shares`) now reads this filing.
    count = share_count(store, nazara, "2026-07-15")
    assert (count.filing_id, count.shares) == (filing_id, 370465024.0)


def test_a_row_the_seed_read_is_never_changed_and_a_disagreement_is_named(store, data_dir, nse):
    nazara = company(store, "NAZARA")
    store.execute(
        "UPDATE shareholding SET total_shares = 1000 WHERE filing_id = (SELECT filing_id FROM filing f"
        " JOIN source s USING (source_id) WHERE s.locator LIKE ?)", (f"%/{SEPT_2026}",))
    store.commit()
    progress = _run(store, data_dir, nse)
    step = progress.snapshot()["steps"][0]
    assert "1 filings differ from their file; the store's rows stand." in step["said"]
    assert "2026-09-30 (total_shares 1000.0 in the store, 384696024.0 in the file)" in step["reason"]
    kept = store.execute(
        "SELECT total_shares FROM shareholding sh JOIN filing f USING (filing_id) JOIN source s USING (source_id)"
        " WHERE s.locator LIKE ?", (f"%/{SEPT_2026}",)).fetchone()
    assert kept["total_shares"] == 1000
    assert "shp/2026-09-30" in _answers(store, nazara)


def test_a_file_not_in_the_archive_is_recorded_absent_and_its_quarter_counted(store, data_dir, tmp_path):
    nse = FakeNse(tmp_path / "state", {SEPT_2026: NotFound()})
    progress = _run(store, data_dir, nse)
    step = progress.snapshot()["steps"][0]
    assert "1 are not in NSE's archive (404)." in step["said"]
    assert "1 not in NSE's archive (404)" in step["reason"]
    assert "shp/2026-09-30" not in _answers(store, company(store, "NAZARA"))


def test_a_file_on_disk_that_is_not_xbrl_is_not_read(store, data_dir, nse):
    _run(store, data_dir, nse)
    (data_dir / "raw/nse/shp-xbrl/NAZARA" / SEPT_2026).write_text("<html>not a filing</html>")
    step = _run(store, data_dir, nse).snapshot()["steps"][0]
    assert "1 the file could not be read" in step["reason"]


def test_in_the_hosts_quiet_hours_nothing_is_asked_and_nothing_is_written(store, data_dir, nse):
    progress = _run(store, data_dir, nse, clock=working_hours)
    assert nse.asked == []
    (step,) = progress.snapshot()["steps"]
    assert step["state"] == "cant_run"
    assert "38 filings were not fetched: 08:00-16:30 IST on a weekday" in step["said"]


def test_what_is_already_here_is_read_without_nsefilings(store, data_dir):
    for path in (p for root in FIXTURES for p in root.rglob("NAZARA/SHP_*.xml")):
        target = data_dir / "raw/nse/shp-xbrl/NAZARA" / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, target)
    progress = _run(store, data_dir, None, nse_missing="NSE's fetcher (nsefilings) is not set up for this TipCheck")
    (step,) = progress.snapshot()["steps"]
    assert step["state"] == "partial" and step["added"] == len(READ)
    assert "filings are not on this computer and were not fetched: NSE's fetcher (nsefilings)" in step["said"]
    # A file found in the data folder gets a source row of its own, so the answer can name it.
    found = store.execute("SELECT detail FROM source WHERE locator LIKE ? AND sha256 IS NOT NULL",
                          (f"%/{SEPT_2026}",)).fetchone()
    assert found["detail"] == "found in the data folder; not fetched by this check"


def test_the_first_refusal_stops_the_fetch_and_is_handed_back(store, data_dir, tmp_path):
    first = "SHP_155940_422709_06042021032528_WEB.xml"  # NAZARA's oldest listed file
    nse = FakeNse(tmp_path / "state", {first: Refused("http 403")})
    progress = _run(store, data_dir, nse)
    assert nse.asked == [first]
    step = progress.snapshot()["steps"][0]
    assert step["state"] == "cant_run"
    assert "NSE refused a request, so the fetch stopped there" in step["said"]
    refused = store.execute("SELECT count(*) FROM source WHERE outcome = 'refused' AND fetched_at = ?", (NOW,))
    assert refused.fetchone()[0] == 1


def test_a_refusal_is_handed_back_and_kept_on_the_context(store, data_dir, tmp_path):
    nse = FakeNse(tmp_path / "state", {"SHP_155940_422709_06042021032528_WEB.xml": Refused("http 403")})
    ctx = Context(store, company(store, "NAZARA"), data_dir, lambda: NOW, evening, lambda words: None, nse=nse, nse_cli=nse)
    ensure_definition(store, registered()["shareholding"])  # as the runner does before every check
    finished = registered()["shareholding"].run(ctx)
    assert "http 403" in finished.nse_refused and ctx.nse_refused == finished.nse_refused


def test_a_refusal_that_cannot_be_saved_still_keeps_every_later_check_from_asking_nse(store, data_dir, tmp_path, monkeypatch):
    """Results quality meets NSE's refusal and the store will not take the `refused` row: shareholding
    and the balance sheet, later in the same run, must still ask NSE nothing."""
    from tipcheckxbrl import fetch as fetching

    real = fetching._record

    def locked(conn, want, at, outcome, sha, detail):
        if outcome == "refused":
            raise sqlite3.OperationalError("database is locked")
        real(conn, want, at, outcome, sha, detail)

    monkeypatch.setattr(fetching, "_record", locked)
    first = "INDAS_70716_453403_30052021014908_WEB.xml"  # NAZARA's first results file
    nse = FakeNse(tmp_path / "state", {first: Refused("http 403")})
    progress = run_checks(store, company(store, "NAZARA"), data_dir, checks=list(registered().values()),
                          now=lambda: NOW, clock=evening, nse=nse, nse_cli=nse)
    assert nse.asked == [first]
    steps = {step["check_id"]: step for step in progress.snapshot()["steps"]}
    assert "NSE refused a request" in steps["results_quality"]["said"]
    assert "NSE refused a request earlier in this run" in steps["shareholding"]["said"]
    assert "NSE refused a request earlier in this run" in steps["balance_sheet"]["said"]


def test_quarters_the_store_lists_no_filing_for_are_missing_not_fewer(store):
    """From the company's first quarter end since 2018 to the latest the store holds for anyone."""
    assert unlisted_quarters(store, company(store, "NAZARA")) == []
    assert unlisted_quarters(store, company(store, "JSLL")) == [
        "2022-12-31", "2023-06-30", "2023-12-31", "2024-06-30", "2024-12-31", "2025-06-30"]
    assert len(unlisted_quarters(store, company(store, "DIACABS"))) == 4
    abbott = unlisted_quarters(store, company(store, "ABBOTINDIA"))
    assert (len(abbott), abbott[0], abbott[-1]) == (31, "2019-03-31", "2026-09-30")


def test_a_company_whose_listed_quarters_all_read_is_partial_when_others_are_unlisted(store, data_dir):
    """ABBOTINDIA's store lists its 2018 quarters alone. Each of the four read must not make the run
    'done, 4 of 4': the 31 quarters since then with no filing listed are counted as not answered."""
    abbott = company(store, "ABBOTINDIA")
    some_file = next(p for root in FIXTURES for p in root.rglob(SEPT_2026))
    for row in store.execute(
        "SELECT s.locator FROM filing f JOIN source s USING (source_id) WHERE f.company_id = ? AND f.kind = 'shareholding'",
        (abbott,)):
        target = data_dir / row["locator"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(some_file, target)  # a stand-in file: its reading differs, so the store's rows stand
    progress = _run(store, data_dir, None, symbol="ABBOTINDIA", nse_missing="not set up")
    step = progress.snapshot()["steps"][0]
    assert (step["state"], step["added"]) == ("partial", 4)
    assert step["said"].startswith("4 of 35 quarter ends since 2018 read. 31 were not.")
    assert "31 no filing listed in this store" in step["reason"]


def test_a_company_with_no_shareholding_filing_since_2018_cannot_run(store, data_dir, nse):
    blank = store.execute(
        "SELECT company_id FROM company c WHERE NOT EXISTS"
        " (SELECT 1 FROM filing f WHERE f.company_id = c.company_id AND f.kind = 'shareholding')"
        " ORDER BY company_id LIMIT 1").fetchone()[0]
    progress = run_checks(store, blank, data_dir, checks=[registered()["shareholding"]],
                          now=lambda: NOW, clock=evening, nse=nse, nse_cli=nse)
    assert progress.snapshot()["steps"][0]["state"] == "cant_run"
    run = read.latest_run(store, blank, "shareholding")
    assert (run["status"], run["origin"], run["n_added"]) == ("cant_run", "app", 0)
    assert "no shareholding filing since 2018" in run["reason"]
    assert nse.asked == []


def test_the_card_shows_the_line_for_the_latest_pledge(store):
    nazara, pvrinox = company(store, "NAZARA"), company(store, "PVRINOX")
    assert read.card_shareholding(store, nazara)["meant_before"]["line"]["evidence_id"] == "shp-pledge-heavy"
    assert read.card_shareholding(store, pvrinox)["meant_before"]["line"]["evidence_id"] == "shp-pledge-band"
