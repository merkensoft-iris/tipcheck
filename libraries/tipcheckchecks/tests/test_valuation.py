"""The valuation, live: step 5's valuation from the results XBRL fetched once in a run, priced on the
day prices the store holds and the shareholding filing's count, one answer per release written as
the app's, and what the screen is told when the prices cannot price a release or there are none."""

from __future__ import annotations

import json

import pytest

from checkstest import NOW, PREFIX, FakeNse, Refused, company, evening, needs_seed, working_hours
from checkstest import data_dir, no_network, nse, seeded_template, store  # noqa: F401  (pytest fixtures)
from pricestest import hold, weekdays
from tipcheckchecks import Context, registered, run_checks
from tipcheckchecks.checks.valuation import SINCE, VERSION, session_before
from tipcheckstore import read
from upstoxday import company_instrument

pytestmark = needs_seed

SEP_2025, JUN_2025 = "release/2025-09-30/C", "release/2025-06-30/C"
"""NAZARA's two releases whose four quarters and balance-sheet filing are all among the fixtures."""
REFUSING = "INDAS_70716_453403_30052021014908_WEB.xml"  # NAZARA's first file, so the first asked
PULLED = "2026-12-29T20:30:00+05:30"


def _hold_nazara(store, first="2025-06-02", last="2026-12-29", fetched_at=PULLED) -> int:
    """NAZARA's closes as Upstox serves them, adjusted for the x4 of 26 Sep 2025: the traded close of
    11 Aug 2025, 1,401.5, reads 350.375. Every other day is 300; no price here but those two is real."""
    closes = dict.fromkeys(weekdays(first, last), 300.0)
    closes.update({"2025-08-11": 1401.5 / 4, "2025-11-11": 256.4})
    closes = {day: close for day, close in closes.items() if first <= day <= last}
    return hold(store, company_instrument(store, company(store, "NAZARA")), closes, fetched_at=fetched_at)


def _run(store, data_dir, nse, symbol="NAZARA", checks=("valuation",), **kw):
    kw.setdefault("clock", evening)
    return run_checks(store, company(store, symbol), data_dir, checks=[registered()[c] for c in checks],
                      now=lambda: NOW, nse=nse, nse_cli=nse, **kw)


def _step(progress, check_id="valuation"):
    return next(s for s in progress.snapshot()["steps"] if s["check_id"] == check_id)


def _answer(store, company_id, subject):
    return next(a for a in read.answers(store, company_id, "valuation") if a["result"]["subject"] == subject)


def test_it_is_registered_as_card_6():
    check = registered()["valuation"]
    assert (check.card_order, check.version, check.title) == (6, VERSION, "What it costs against what it earns")
    assert list(registered()).index("valuation") == list(registered()).index("balance_sheet") - 1


def test_with_no_prices_held_it_cannot_run_asks_nobody_and_the_studys_answers_stay(store, data_dir, nse):
    nazara = company(store, "NAZARA")
    before = _answer(store, nazara, SEP_2025)["result"]
    step = _step(_run(store, data_dir, nse))
    assert step["state"] == "cant_run" and step["reason"] == "no day prices are held for this company"
    assert step["said"] == "No day prices are held for this company. Sign in to Upstox, pull its prices, and run this again."
    assert nse.asked == []  # no filing is fetched for a valuation it cannot price
    assert _answer(store, nazara, SEP_2025)["result"]["result_id"] == before["result_id"]
    run = read.latest_run(store, nazara, "valuation")
    assert (run["status"], run["origin"], run["version"], run["n_added"]) == ("cant_run", "app", VERSION, 0)


def test_it_fetches_what_is_listed_since_2017_from_the_archive_alone(store, data_dir, nse):
    _hold_nazara(store)
    _run(store, data_dir, nse)
    assert len(nse.asked) == 23 and len(set(nse.asked)) == 23
    assert nse.urls and all(url.startswith(PREFIX) for url in nse.urls)  # NSE's public archive, never its /api/
    assert all("/api/" not in url and "www.nseindia.com" not in url for url in nse.urls)


def test_nazaras_jul_sep_2025_is_priced_on_the_filings_count_not_four_times_too_low(store, data_dir, nse):
    """Phase 1's data defect: the study priced this release on an EPS-implied 79.9M shares, after the
    4:1 bonus-and-split, and read a P/E of 29.0, about four times too low. The shareholding filing
    says 370.5M; the seed corrected the study's P/E to 134.4, and the live check reads the same."""
    nazara = company(store, "NAZARA")
    study = _answer(store, nazara, SEP_2025)["measures"]
    corrected = {row["name"]: row for row in store.execute(
        "SELECT c.* FROM import_correction c JOIN result r USING (result_id)"
        " WHERE r.company_id = ? AND r.check_id = 'valuation' AND r.subject = ?", (nazara, SEP_2025))}
    _hold_nazara(store)
    progress = _run(store, data_dir, nse)

    answer = _answer(store, nazara, SEP_2025)
    result, m = answer["result"], answer["measures"]
    assert result["version"] == VERSION and result["status"] == "ok"
    assert (m["price"]["value"], m["price_date"]["text"]) == (256.4, "2025-11-11")  # the last session before 12 Nov
    assert m["shares"]["value"] == 370465024.0
    assert m["shares_source"]["text"] == "shareholding filing as of 2025-09-30: 370,465,024 shares"
    assert m["market_value"]["value"] == pytest.approx(corrected["market_value"]["corrected"], rel=1e-12)
    assert m["pe"]["value"] == pytest.approx(corrected["pe"]["corrected"], rel=1e-6)
    assert m["pe"]["value"] / corrected["pe"]["as_imported"] == pytest.approx(4.637, abs=0.001)
    assert m["pb"]["value"] == pytest.approx(corrected["pb"]["corrected"], rel=1e-6)
    assert study["pe"]["value"] == pytest.approx(corrected["pe"]["corrected"], rel=1e-12)  # the seed's own
    assert m["ev_ebitda"]["status"] == "ok" and m["ev_ebitda"]["value"] > 0
    # One earlier P/E on its basis (Apr-Jun 2025), short of the two its own history needs.
    assert m["pe_vs_own_median"]["status"] == "not_measured"

    run = read.latest_run(store, nazara, "valuation")
    assert (run["origin"], run["version"], run["study_id"], run["status"]) == ("app", VERSION, None, "partial")
    assert json.loads(store.execute(
        "SELECT params FROM check_def WHERE check_id = 'valuation' AND version = ?", (VERSION,)
    ).fetchone()["params"])["since"] == SINCE
    step = _step(progress)
    assert step["said"].startswith("2 of 23 releases since 2018 valued. 21 were not.")
    assert (step["added"], step["overwritten"], step["kept"]) == (0, 0, 2)  # both replace a study answer
    # The study's answer it replaced is kept, as a new check version keeps it (docs/store.md rule 5).
    kept = read.history(store, nazara, "valuation")[0]["kept"]
    assert {(k["subject"], k["why"]) for k in kept} >= {(SEP_2025, "check_version")}


def test_a_close_adjusted_for_a_later_split_is_paired_with_the_carried_count(store, data_dir, nse):
    _hold_nazara(store)
    _run(store, data_dir, nse)
    m = _answer(store, company(store, "NAZARA"), JUN_2025)["measures"]
    assert m["price"]["value"] == pytest.approx(350.375) and m["price_date"]["text"] == "2025-08-11"
    assert m["shares"]["value"] == 92616256.0 * 4
    assert "x4 split 2025-09-26 (the close is adjusted to 2026-12-29)" in m["shares_source"]["text"]
    assert m["market_value"]["value"] == pytest.approx(1401.5 * 92616256.0)  # the traded close x the count then


def test_a_release_before_the_first_close_held_is_not_written_and_says_why(store, data_dir, nse):
    _hold_nazara(store, first="2025-09-01")
    _run(store, data_dir, nse)
    nazara = company(store, "NAZARA")
    assert _answer(store, nazara, JUN_2025)["result"]["version"].startswith("study:")
    assert _answer(store, nazara, SEP_2025)["result"]["version"] == VERSION
    reason = read.latest_run(store, nazara, "valuation")["reason"]
    assert "1 released before the day prices held begin (2025-09-01), so there is no close before it" in reason


def test_a_release_after_the_prices_were_pulled_is_not_priced_on_an_old_close(store, data_dir, nse):
    _hold_nazara(store, last="2025-11-10", fetched_at="2025-11-10T20:00:00+05:30")
    _run(store, data_dir, nse)
    nazara = company(store, "NAZARA")
    assert _answer(store, nazara, SEP_2025)["result"]["version"].startswith("study:")
    assert _answer(store, nazara, JUN_2025)["result"]["version"] == VERSION
    reason = read.latest_run(store, nazara, "valuation")["reason"]
    assert ("1 released after the day prices held were pulled (to 2025-11-10), so the close before it is not "
            "in: pull the prices again") in reason


def test_the_session_a_close_before_the_day_can_be_on_skips_the_weekend():
    assert session_before("2025-11-12") == "2025-11-11"
    assert session_before("2025-11-10") == "2025-11-07"  # a Monday: Friday's close


def test_a_count_a_missing_split_would_make_wrong_is_not_used(store, data_dir, nse):
    """Phase 1 screen 19, state f: without the x4 in the store, Apr-Jun 2025's count cannot be carried
    to the date the close is adjusted to, and the later filing says so. No valuation, rather than one
    off by four."""
    nazara = company(store, "NAZARA")
    with store:
        store.execute("DELETE FROM corporate_action WHERE company_id = ? AND kind = 'split'", (nazara,))
    _hold_nazara(store)
    _run(store, data_dir, nse)
    assert _answer(store, nazara, JUN_2025)["result"]["version"].startswith("study:")
    reason = read.latest_run(store, nazara, "valuation")["reason"]
    assert "with no split or bonus on record to explain it" in reason


def test_after_results_quality_in_the_same_run_nothing_is_asked_twice(store, data_dir, nse):
    _hold_nazara(store)
    progress = _run(store, data_dir, nse, checks=("results_quality", "valuation", "balance_sheet"))
    assert len(nse.asked) == 23 and len(set(nse.asked)) == 23  # once, by results quality
    assert all(url.startswith(PREFIX) for url in nse.urls)
    assert ("18 filings are not on this computer: this run asked NSE for them once already, and does not ask twice."
            in _step(progress)["said"])


def test_the_card_shows_the_line_for_its_finding_with_its_cases(store, data_dir, nse):
    nazara = company(store, "NAZARA")
    _hold_nazara(store)
    _run(store, data_dir, nse)
    card = read.card_valuation(store, nazara)
    # The latest release's is still the study's (its file was not fetched); its P/E is the line's finding.
    assert card["meant_before"]["line"]["evidence_id"] == "val-pe" and card["meant_before"]["line"]["n"] == 3152
    assert (card["app"], card["studies"]) == (2, card["of"] - 2)


def test_in_the_hosts_quiet_hours_nothing_is_asked_and_what_is_here_is_read(store, data_dir, nse):
    _hold_nazara(store)
    progress = _run(store, data_dir, nse, clock=working_hours)
    assert nse.asked == []
    step = _step(progress)
    assert step["state"] == "cant_run"
    assert "23 filings were not fetched: 08:00-16:30 IST on a weekday" in step["said"]


def test_a_refusal_is_handed_back_so_the_runner_asks_nse_nothing_more(store, data_dir, tmp_path):
    _hold_nazara(store)
    nse = FakeNse(tmp_path / "state", {REFUSING: Refused("http 403")})
    ctx = Context(store, company(store, "NAZARA"), data_dir, lambda: NOW, evening, lambda words: None, nse=nse, nse_cli=nse)
    finished = registered()["valuation"].run(ctx)
    assert "http 403" in finished.nse_refused
    assert nse.asked == [REFUSING]


def test_a_company_with_no_results_filing_since_2018_cannot_run(store, data_dir, nse):
    blank = store.execute(
        "SELECT company_id FROM company c WHERE NOT EXISTS"
        " (SELECT 1 FROM filing f WHERE f.company_id = c.company_id AND f.kind = 'results')"
        " ORDER BY company_id LIMIT 1").fetchone()[0]
    progress = run_checks(store, blank, data_dir, checks=[registered()["valuation"]],
                          now=lambda: NOW, clock=evening, nse=nse, nse_cli=nse)
    assert _step(progress)["state"] == "cant_run"
    assert "no results filing since 2018" in read.latest_run(store, blank, "valuation")["reason"]
    assert nse.asked == []
