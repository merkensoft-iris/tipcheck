"""Results quality, live: the fetch, step 1 from the store's figures, step 5's signs from the files,
one answer per release written as the app's, and what the screen is told when something stops it."""

from __future__ import annotations

import json

from checkstest import NOW, FakeNse, Refused, company, evening, needs_seed, working_hours
from checkstest import data_dir, no_network, nse, seeded_template, store  # noqa: F401  (pytest fixtures)
from tipcheckchecks import Context, registered, run_checks
from tipcheckchecks.checks.results_quality import SINCE, VERSION, StoreStep1
from tipcheckstore import read

pytestmark = needs_seed

ANSWERED = "release/2025-09-30/C"
"""NAZARA's Jul-Sep 2025: the one release whose file, year-earlier and six-months-earlier filings
are all among the fixtures, so it is the one a run over them can answer."""


def _run(store, data_dir, nse, symbol="NAZARA", **kw):
    kw.setdefault("clock", evening)
    return run_checks(store, company(store, symbol), data_dir, checks=[registered()["results_quality"]],
                      now=lambda: NOW, nse=nse, nse_cli=nse, **kw)


def _answer(store, company_id, subject):
    return next(a for a in read.answers(store, company_id, "results_quality") if a["result"]["subject"] == subject)


def test_it_fetches_what_is_listed_since_2017_and_not_yet_here(store, data_dir, nse):
    _run(store, data_dir, nse)
    # NAZARA filed from 2021: every one of its 23 files was asked for, once, oldest first.
    assert len(nse.asked) == 23 and len(set(nse.asked)) == 23
    assert all(url.startswith("https://nsearchives.nseindia.in/corporate/xbrl/") for url in nse.urls)  # never NSE's /api/
    assert (data_dir / "raw/nse/results-xbrl/NAZARA/INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml").is_file()
    nse.asked.clear()
    _run(store, data_dir, nse)
    assert len(nse.asked) == 18  # the five fetched are not asked again; the failures are


def test_one_answer_holds_step_1_and_step_5_and_is_the_apps(store, data_dir, nse):
    progress = _run(store, data_dir, nse)
    nazara = company(store, "NAZARA")
    (step,) = progress.snapshot()["steps"]
    assert step["state"] == "partial" and step["kept"] == 1 and step["added"] == 0

    answer = _answer(store, nazara, ANSWERED)
    result, measures = answer["result"], answer["measures"]
    assert result["version"] == VERSION and result["code"] == "down"
    assert measures["direction"]["text"] == "down"                     # step 1
    assert measures["profit"]["value"] == -339300000.0                  # step 1, the store's figure
    assert measures["base_used"]["text"] == "YoY vs 2409"
    # Step 5, on a quarter that got worse: v4's mirror signs, as the study read them.
    assert measures["signs_list"]["text"] == "margin up; exceptional loss"
    assert measures["signs_against"]["value"] == 2

    run = read.latest_run(store, nazara, "results_quality")
    assert (run["origin"], run["version"], run["study_id"], run["status"]) == ("app", VERSION, None, "partial")
    assert "releases not answered" in run["reason"]
    assert json.loads(store.execute(
        "SELECT params FROM check_def WHERE check_id = 'results_quality' AND version = ?", (VERSION,)
    ).fetchone()["params"])["since"] == SINCE

    # The study's answer it replaced is kept, as a new check version keeps it (docs/store.md rule 5).
    (kept,) = read.history(store, nazara, "results_quality")[0]["kept"]
    assert (kept["subject"], kept["why"], kept["version"]) == (ANSWERED, "check_version", "study:results-reaction-18-v4-forward")


def test_a_release_it_cannot_read_yet_keeps_its_answer_and_is_counted(store, data_dir, nse):
    progress = _run(store, data_dir, nse)
    nazara = company(store, "NAZARA")
    latest = _answer(store, nazara, "release/2026-09-30/C")["result"]
    assert latest["version"].startswith("study:")  # its file was not fetched: the study's stays
    step = progress.snapshot()["steps"][0]
    assert step["said"] == ("1 of 23 quarters since 2018 read. 22 were not. 5 of 23 filings fetched from NSE. "
                            "18 could not be fetched this time; the next run asks again.")
    # Which and why is the run's reason, one count per cause; each file's URL stays in its source row.
    assert step["reason"] == ("22 of 23 releases not answered: 18 the fetch failed: not among the fixtures; "
                              "4 an earlier filing is unavailable: the fetch failed: not among the fixtures")


def test_in_the_hosts_quiet_hours_nothing_is_asked_and_what_is_here_is_read(store, data_dir, nse):
    progress = _run(store, data_dir, nse, clock=working_hours)
    assert nse.asked == []
    (step,) = progress.snapshot()["steps"]
    assert step["state"] == "cant_run"
    assert "23 filings were not fetched: 08:00-16:30 IST on a weekday" in step["said"]


def test_the_first_refusal_stops_the_fetch(store, data_dir, tmp_path):
    nse = FakeNse(tmp_path / "state", {"INDAS_70716_453403_30052021014908_WEB.xml": Refused("http 403")})
    progress = _run(store, data_dir, nse)
    assert nse.asked == ["INDAS_70716_453403_30052021014908_WEB.xml"]
    assert "NSE refused a request, so the fetch stopped there" in progress.snapshot()["steps"][0]["said"]
    refused = store.execute("SELECT count(*) FROM source WHERE outcome = 'refused' AND fetched_at = ?", (NOW,))
    assert refused.fetchone()[0] == 1


def test_a_refusal_is_handed_back_so_the_runner_asks_nse_nothing_more(store, data_dir, tmp_path):
    nse = FakeNse(tmp_path / "state", {"INDAS_70716_453403_30052021014908_WEB.xml": Refused("http 403")})
    ctx = Context(store, company(store, "NAZARA"), data_dir, lambda: NOW, evening, lambda words: None, nse=nse, nse_cli=nse)
    assert "http 403" in registered()["results_quality"].run(ctx).nse_refused
    fine = FakeNse(tmp_path / "state2")
    ctx = Context(store, company(store, "PVRINOX"), data_dir, lambda: NOW, evening, lambda words: None, nse=fine, nse_cli=fine)
    assert registered()["results_quality"].run(ctx).nse_refused is None


def test_a_refusal_is_kept_on_the_context_before_anything_after_the_fetch_can_raise(store, data_dir, tmp_path, monkeypatch):
    from tipcheckchecks.checks import results_quality

    def broken(*args):
        raise RuntimeError("step 1 broke")

    monkeypatch.setattr(results_quality, "StoreStep1", broken)
    nse = FakeNse(tmp_path / "state", {"INDAS_70716_453403_30052021014908_WEB.xml": Refused("http 403")})
    seen = {}

    class Later:
        check_id, version, title, card_order, params = "price_reaction", "test/1", "A stand-in", 2, "{}"

        def run(self, ctx):
            seen.update(nse=ctx.nse, missing=ctx.nse_missing)
            return results_quality.Finished("cant_run", "Looked.", "test")

    progress = run_checks(store, company(store, "NAZARA"), data_dir, checks=[registered()["results_quality"], Later()],
                          now=lambda: NOW, clock=evening, nse=nse, nse_cli=nse)
    assert progress.snapshot()["steps"][0]["state"] == "failed"
    assert seen["nse"] is None and "http 403" in seen["missing"]


def test_without_nsefilings_only_what_is_here_is_read(store, data_dir):
    progress = _run(store, data_dir, None, nse_missing="NSE's fetcher (nsefilings) is not set up for this TipCheck")
    (step,) = progress.snapshot()["steps"]
    assert step["state"] == "cant_run"
    assert "23 filings are not on this computer and were not fetched: NSE's fetcher (nsefilings)" in step["said"]


def test_a_company_with_no_results_filing_since_2018_cannot_run(store, data_dir, nse):
    blank = store.execute(
        "SELECT company_id FROM company c WHERE NOT EXISTS"
        " (SELECT 1 FROM filing f WHERE f.company_id = c.company_id AND f.kind = 'results')"
        " ORDER BY company_id LIMIT 1").fetchone()[0]
    progress = run_checks(store, blank, data_dir, checks=[registered()["results_quality"]],
                          now=lambda: NOW, clock=evening, nse=nse, nse_cli=nse)
    assert progress.snapshot()["steps"][0]["state"] == "cant_run"
    run = read.latest_run(store, blank, "results_quality")
    assert (run["status"], run["origin"], run["n_added"]) == ("cant_run", "app", 0)
    assert "no results filing since 2018" in run["reason"]
    assert nse.asked == []


def test_step_1_from_the_store_agrees_with_the_studies_directions(store):
    for symbol in ("NAZARA", "PVRINOX", "HONASA"):
        company_id = company(store, symbol)
        step1 = StoreStep1(store, company_id)
        for answer in read.answers(store, company_id, "results_quality", subject_like="release/%"):
            _, period_end, basis = answer["result"]["subject"].split("/")
            part = step1.part(store, company_id, period_end, basis)
            theirs = answer["result"]["code"] if answer["result"]["status"] == "ok" else None
            assert (part.direction if part else None) == theirs, (symbol, period_end)


def test_a_half_year_gets_no_direction_and_says_why(store):
    honasa = company(store, "HONASA")
    part = StoreStep1(store, honasa).part(store, honasa, "2025-09-30", "C")
    assert (part.direction, part.status) == (None, "not_in_filing")
    assert part.reason == "this filing gives only half-year figures"
