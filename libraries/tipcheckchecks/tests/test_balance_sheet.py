"""The balance sheet, live: the results XBRL fetched once in a run, step 5's balance sheet from the
files, one answer per release written as the app's, and what the screen is told when something
stops it or the company is one whose balance sheet is not read this way."""

from __future__ import annotations

import json

import pytest

from checkstest import NOW, PREFIX, FakeNse, Refused, company, evening, needs_seed, working_hours
from checkstest import data_dir, no_network, nse, seeded_template, store  # noqa: F401  (pytest fixtures)
from tipcheckchecks import Context, registered, run_checks
from tipcheckchecks.checks.balance_sheet import SINCE, VERSION
from tipcheckstore import read

pytestmark = needs_seed

ANSWERED = "release/2025-09-30/C"
"""NAZARA's Jul-Sep 2025: a September half-year whose own balance sheet and the one a year earlier
(Jul-Sep 2024) are both among the fixtures."""
REFUSING = "INDAS_70716_453403_30052021014908_WEB.xml"  # NAZARA's first file, so the first asked


def _run(store, data_dir, nse, symbol="NAZARA", checks=("balance_sheet",), **kw):
    kw.setdefault("clock", evening)
    return run_checks(store, company(store, symbol), data_dir, checks=[registered()[c] for c in checks],
                      now=lambda: NOW, nse=nse, nse_cli=nse, **kw)


def _step(progress, check_id="balance_sheet"):
    return next(s for s in progress.snapshot()["steps"] if s["check_id"] == check_id)


def _answer(store, company_id, subject):
    return next(a for a in read.answers(store, company_id, "balance_sheet") if a["result"]["subject"] == subject)


def test_it_is_registered_after_results_quality_as_card_7():
    checks = registered()
    assert list(checks)[:1] == ["results_quality"] and "balance_sheet" in checks
    check = checks["balance_sheet"]
    assert (check.card_order, check.version, check.title) == (7, VERSION, "Borrowings, cash and receivables")


def test_it_fetches_what_is_listed_since_2017_from_the_archive_alone(store, data_dir, nse):
    _run(store, data_dir, nse)
    assert len(nse.asked) == 23 and len(set(nse.asked)) == 23
    assert nse.urls and all(url.startswith(PREFIX) for url in nse.urls)  # NSE's public archive, never its /api/
    assert all("/api/" not in url and "www.nseindia.com" not in url for url in nse.urls)


def test_after_results_quality_in_the_same_run_nothing_is_asked_twice(store, data_dir, nse):
    progress = _run(store, data_dir, nse, checks=("results_quality", "balance_sheet"))
    assert len(nse.asked) == 23 and len(set(nse.asked)) == 23  # once, by results quality
    assert all(url.startswith(PREFIX) for url in nse.urls)
    said = _step(progress)["said"]
    assert said == ("5 of 23 releases since 2018 read. 18 were not. 18 filings are not on this computer: "
                    "this run asked NSE for them once already, and does not ask twice. "
                    "What is already on this computer was read.")
    # The next run asks again for what failed, once.
    nse.asked.clear()
    _run(store, data_dir, nse, checks=("results_quality", "balance_sheet"))
    assert len(nse.asked) == 18 and len(set(nse.asked)) == 18


def test_each_release_is_read_off_its_half_year_balance_sheet_and_is_the_apps(store, data_dir, nse):
    nazara = company(store, "NAZARA")
    study = _answer(store, nazara, ANSWERED)
    progress = _run(store, data_dir, nse)
    step = _step(progress)
    assert step["state"] == "partial" and (step["added"], step["kept"]) == (1, 4)

    answer = _answer(store, nazara, ANSWERED)
    result, measures = answer["result"], answer["measures"]
    assert result["version"] == VERSION
    assert measures["balance_sheet_quarter"]["text"] == "2025-09-30"
    # The same figures the study read off the same filings.
    for name in ("de", "de_change", "fcf", "goodwill_share", "ocf_vs_pat"):
        assert measures[name]["value"] == pytest.approx(study["measures"][name]["value"], rel=1e-9), name
    assert measures["fcf_positive"]["text"] == "no"
    # A quarter reads the latest March or September balance sheet before it.
    june = _answer(store, nazara, "release/2025-06-30/C")["measures"]
    assert june["balance_sheet_quarter"]["text"] == "2025-03-31"

    run = read.latest_run(store, nazara, "balance_sheet")
    assert (run["origin"], run["version"], run["study_id"], run["status"]) == ("app", VERSION, None, "partial")
    assert run["reason"] == "18 of 23 releases not answered: 18 the fetch failed: not among the fixtures"
    assert json.loads(store.execute(
        "SELECT params FROM check_def WHERE check_id = 'balance_sheet' AND version = ?", (VERSION,)
    ).fetchone()["params"])["since"] == SINCE

    # The study's answer it replaced is kept, as a new check version keeps it (docs/store.md rule 5).
    kept = read.history(store, nazara, "balance_sheet")[0]["kept"]
    assert {(k["subject"], k["why"]) for k in kept} >= {(ANSWERED, "check_version")}


def test_a_figure_the_filings_cannot_give_yet_says_which_kind_of_gap(store, data_dir, nse):
    _run(store, data_dir, nse)
    march = _answer(store, company(store, "NAZARA"), "release/2025-03-31/C")["measures"]
    # The March 2024 balance sheet was not fetched (not among the fixtures): not yet, not nothing.
    assert march["de_change"]["status"] == "unavailable" and march["de_change"]["value"] is None
    assert "the balance sheet a year earlier" in march["de_change"]["reason"]
    assert march["receivables_gap"]["status"] == "unavailable"


def test_a_release_it_cannot_read_yet_keeps_its_answer(store, data_dir, nse):
    _run(store, data_dir, nse)
    latest = _answer(store, company(store, "NAZARA"), "release/2026-09-30/C")["result"]
    assert latest["version"].startswith("study:")  # its file was not fetched: the study's stays


def test_a_banks_balance_sheet_is_not_read_and_each_release_says_so(store, data_dir, nse):
    progress = _run(store, data_dir, nse, symbol="AUBANK")
    aubank = company(store, "AUBANK")
    answer = _answer(store, aubank, "release/2025-09-30/S")
    assert answer["result"]["version"] == VERSION
    assert {m["status"] for m in answer["measures"].values()} == {"not_applicable"}
    assert {m["reason"] for m in answer["measures"].values()} == {"a bank's balance sheet is not read this way"}
    assert "No figure is worked out: a bank's balance sheet is not read this way; each release says so." in _step(progress)["said"]
    meant = read.balance_sheet_meant_before(store, answer)  # no line: the finding is not known
    assert meant["line"] is None
    assert "a bank's balance sheet is not read this way" in meant["none_because"]


def test_a_held_back_balance_sheet_filing_is_named(store, data_dir, nse):
    _run(store, data_dir, nse, symbol="PATELENG")
    reason = read.latest_run(store, company(store, "PATELENG"), "balance_sheet")["reason"]
    assert "the balance-sheet filing is held_back: what period this filing's figures cover is not settled" in reason


def test_the_card_shows_the_line_for_its_finding_with_its_cases(store, data_dir, nse):
    _run(store, data_dir, nse)
    meant = read.card_balance_sheet(store, company(store, "NAZARA"))["meant_before"]
    assert meant["line"]["evidence_id"] == "bs-de" and meant["line"]["n"] == 3152


def test_in_the_hosts_quiet_hours_nothing_is_asked_and_what_is_here_is_read(store, data_dir, nse):
    progress = _run(store, data_dir, nse, clock=working_hours)
    assert nse.asked == []
    step = _step(progress)
    assert step["state"] == "cant_run"
    assert "23 filings were not fetched: 08:00-16:30 IST on a weekday" in step["said"]


def test_after_a_refusal_in_the_run_nse_is_not_asked_again(store, data_dir, tmp_path):
    nse = FakeNse(tmp_path / "state", {REFUSING: Refused("http 403")})
    progress = _run(store, data_dir, nse, checks=("results_quality", "balance_sheet"))
    assert nse.asked == [REFUSING]
    assert "NSE refused a request earlier in this run (http 403)" in _step(progress)["said"]


def test_after_the_fetch_broke_in_the_run_the_balance_sheet_says_so_and_asks_nothing(store, data_dir, tmp_path):
    nse = FakeNse(tmp_path / "state", {REFUSING: OSError("connection reset")})
    progress = _run(store, data_dir, nse, checks=("results_quality", "balance_sheet"))
    assert nse.asked == [REFUSING]
    assert _step(progress, "results_quality")["state"] == "failed"
    assert ("23 filings are not on this computer: the fetch earlier in this run stopped with an error "
            "(OSError: connection reset).") in _step(progress)["said"]


def test_a_refusal_is_handed_back_so_the_runner_asks_nse_nothing_more(store, data_dir, tmp_path):
    nse = FakeNse(tmp_path / "state", {REFUSING: Refused("http 403")})
    ctx = Context(store, company(store, "NAZARA"), data_dir, lambda: NOW, evening, lambda words: None, nse=nse, nse_cli=nse)
    finished = registered()["balance_sheet"].run(ctx)
    assert "http 403" in finished.nse_refused
    assert "NSE refused a request, so the fetch stopped there" in finished.said


def test_without_nsefilings_only_what_is_here_is_read(store, data_dir):
    progress = _run(store, data_dir, None, nse_missing="NSE's fetcher (nsefilings) is not set up for this TipCheck")
    step = _step(progress)
    assert step["state"] == "cant_run"
    assert "23 filings are not on this computer and were not fetched: NSE's fetcher (nsefilings)" in step["said"]


def test_a_company_with_no_results_filing_since_2018_cannot_run(store, data_dir, nse):
    blank = store.execute(
        "SELECT company_id FROM company c WHERE NOT EXISTS"
        " (SELECT 1 FROM filing f WHERE f.company_id = c.company_id AND f.kind = 'results')"
        " ORDER BY company_id LIMIT 1").fetchone()[0]
    progress = run_checks(store, blank, data_dir, checks=[registered()["balance_sheet"]],
                          now=lambda: NOW, clock=evening, nse=nse, nse_cli=nse)
    assert _step(progress)["state"] == "cant_run"
    run = read.latest_run(store, blank, "balance_sheet")
    assert (run["status"], run["origin"], run["n_added"]) == ("cant_run", "app", 0)
    assert "no results filing since 2018" in run["reason"]
    assert nse.asked == []
