"""How price took past results, on made-up prices only: every measure against a plain second working of it,
the session a release is read on, when a result is followed, ignored or opposed, and what the check says for
results nothing judged, a short session, a market file made before the one-session average, prices that do
not reach, and a study's answer these prices or the store's direction cannot replace."""

from __future__ import annotations

import statistics
from datetime import datetime

import pytest

from checkstest import company, needs_seed
from checkstest import data_dir, no_network, seeded_template, store  # noqa: F401  (pytest fixtures)
from pricestest import (
    BOUGHT, CLOCK, DAYS, NIFTY, NIFTY_IT, RELEASED, SECTOR, STOCK, gap, hold, hold_all, hold_market, rising, value, weekdays,
)
from pricestest import made_up  # noqa: F401  (a pytest fixture)
from tipcheckchecks import registered, run_checks
from tipcheckchecks.checks import price_reaction as pr
from tipcheckchecks.checks import vs_market as vm
from tipcheckmarket import MarketFile
from tipcheckstore import read
from tipcheckstore.save import Answer, Measure, RunSpec, save_run
from tipcheckxbrl.run import IST
from upstoxday import NIFTYBEES, company_instrument

pytestmark = needs_seed
BEFORE = "2026-07-30"  # RELEASED's own day: its close is the last one before the release
SUBJECT = "release/2026-06-30/C"


def run(m, *clock):
    return m.run(pr.CHECK, *clock), read.card_price_reaction(m.conn, m.id)


def judge(m, code, period_end="2026-06-30", status="ok", reason=None, version="1.0.0"):
    """The store's results-quality answer for a release, as the check before this one leaves it."""
    with m.conn:
        m.conn.execute("INSERT OR IGNORE INTO check_def (check_id, version, title, card_order, params) VALUES ('results_quality', ?, 'made up', 1, '{}')", (version,))
    save_run(m.conn, RunSpec(company_id=m.id, check_id="results_quality", version=version, origin="app", started_at=RELEASED),
             [Answer(m.id, "results_quality", f"release/{period_end}/C", period_end, code=code, status=status, reason=reason)])


def jump(percent, day=BOUGHT, closes=STOCK):
    """The closes with `percent` on the day before's at `day`, and everything after it moved along."""
    days = sorted(closes)
    factor = closes[days[days.index(day) - 1]] * (1 + percent / 100) / closes[day]
    return {d: c * factor if d >= day else c for d, c in closes.items()}


def answers(m):
    return {a["result"]["subject"]: a for a in read.answers(m.conn, m.id, "price_reaction")}


def over(closes, start, end):
    return 100 * (closes[end] / closes[start] - 1)


# --- the numbers --------------------------------------------------------------


def test_every_measure_agrees_with_a_plain_second_working_of_it(made_up):
    stock = jump(3.2)
    hold(made_up.conn, NIFTYBEES, NIFTY)
    hold(made_up.conn, NIFTY_IT, jump(1.4, closes=SECTOR))
    hold(made_up.conn, made_up.key, stock, opens={BOUGHT: stock[BEFORE] * 1.01})
    market = hold_market(made_up.data)
    judge(made_up, "up")
    step, card = run(made_up)
    assert (step["state"], step["reason"]) == ("done", None)
    assert step["said"] == "1 of 1 results since 2018 have a next session in the prices held to 2026-12-29, and 1 of those is judged."
    answer = answers(made_up)[SUBJECT]
    assert (answer["result"]["code"], answer["result"]["status"], answer["result"]["version"]) == ("followed", "ok", "1.0.0")
    at = DAYS.index(BOUGHT)
    words = {"last_close_before": BEFORE, "first_session": BOUGHT, "reaction_session": BOUGHT, "released_at": RELEASED,
             "results_direction": "up", "reaction_sector_index": "Nifty IT", "sector_vs_results": "with the results", "market_vs_results": "flat"}
    assert {name: value(answer, name) for name in words} == words
    # PENY is under a rupee and left out; the others had traded on both days.
    shares = [over(market[name], BEFORE, BOUGHT) for name in ("ALPH", "BETA", "GAMM", "STOP")]
    beside = {"market_move": ("excess_vs_market", over(NIFTY, BEFORE, BOUGHT)), "sector_index_move": ("excess_vs_sector_index", 1.4),
              "average_move": ("excess_vs_average", statistics.fmean(shares)), "median_move": ("excess_vs_median", statistics.median(shares))}
    assert value(answer, "reaction_return") == pytest.approx(3.2)
    for name, (excess, other) in beside.items():
        assert value(answer, name) == pytest.approx(other, abs=0.02), name
        assert value(answer, excess) == pytest.approx(3.2 - other, abs=0.02), excess
    assert [value(answer, f"average_{k}") for k in ("stocks", "unexplained", "under_1")] == [4, 0, 1]
    own = {"gap": 1.0, "reaction_2session": over(stock, DAYS[at - 2], BOUGHT), "reaction_5session": over(stock, BEFORE, DAYS[at + 4]),
           **{f"runup{n}": over(stock, DAYS[at - 1 - n], BEFORE) for n in (10, 20, 60)}}
    for name, expected in own.items():
        assert value(answer, name) == pytest.approx(expected), name
    assert card["tally"].counts == {"followed": 1}


@pytest.mark.parametrize("way, percent, code", [
    ("up", 2.001, "followed"), ("up", 1.99, "ignored"), ("up", -1.99, "ignored"), ("up", -2.001, "opposed"),
    ("down", -2.001, "followed"), ("down", 2.001, "opposed"), ("down", 0.0, "ignored"), (None, 9.0, None),
])
def test_two_percent_with_or_against_the_results(way, percent, code):
    assert pr.read_reaction(way, percent) == code


@pytest.mark.parametrize("released, before, session", [
    ("2026-07-30T08:00:00+05:30", "2026-07-29", "2026-07-30"),  # before the open
    ("2026-07-30T11:00:00+05:30", "2026-07-29", "2026-07-30"),  # while it is open
    ("2026-07-30T15:29:59+05:30", "2026-07-29", "2026-07-30"),
    ("2026-07-30T15:30:00+05:30", "2026-07-30", "2026-07-31"),  # after the close
    ("2026-07-31T19:00:00+05:30", "2026-07-31", "2026-08-03"),  # a Friday evening
    ("2026-08-01T12:00:00+05:30", "2026-07-31", "2026-08-03"),  # a Saturday
    ("2026-07-30T04:00:00+00:00", "2026-07-29", "2026-07-30"),  # 09:30 in India
])
def test_the_session_a_release_is_read_on(made_up, released, before, session):
    hold_all(made_up)
    made_up.release("2026-03-31", released)
    run(made_up)
    answer = answers(made_up)["release/2026-03-31/C"]
    assert (value(answer, "last_close_before"), value(answer, "reaction_session")) == (before, session)
    assert value(answer, "reaction_return") == pytest.approx(over(STOCK, before, session))


def test_a_holiday_is_passed_over(made_up):
    open_days = [d for d in DAYS if d != BOUGHT]
    for key, closes in ((NIFTYBEES, NIFTY), (NIFTY_IT, SECTOR), (made_up.key, STOCK)):
        hold(made_up.conn, key, {d: closes[d] for d in open_days})
    hold_market(made_up.data, open_days)
    run(made_up)
    answer = answers(made_up)[SUBJECT]
    assert (value(answer, "last_close_before"), value(answer, "reaction_session")) == (BEFORE, "2026-08-03")
    assert value(answer, "average_stocks") == 4  # still one session


# --- a short special session --------------------------------------------------

MUHURAT = "2026-11-08"  # a Sunday


def with_muhurat(closes, percent):
    """The closes with a Muhurat hour that moves `percent`, the sessions after it as they were."""
    return dict(sorted({**closes, MUHURAT: closes["2026-11-06"] * (1 + percent / 100)}.items()))


def test_a_short_session_is_folded_into_the_one_after_it(made_up):
    stock = with_muhurat(jump(4, "2026-11-09"), -3)
    hold(made_up.conn, NIFTYBEES, with_muhurat(NIFTY, 0.3))
    hold(made_up.conn, NIFTY_IT, with_muhurat(SECTOR, 0.3))
    hold(made_up.conn, made_up.key, stock, opens={MUHURAT: stock["2026-11-06"] * 0.99})
    hold_market(made_up.data)
    made_up.release("2026-09-30", "2026-11-06T18:00:00+05:30")
    judge(made_up, "up", "2026-09-30")
    step, _ = run(made_up)
    answer = answers(made_up)["release/2026-09-30/C"]
    assert [value(answer, k) for k in ("last_close_before", "first_session", "reaction_session")] == ["2026-11-06", MUHURAT, "2026-11-09"]
    assert value(answer, "reaction_return") == pytest.approx(4) and answer["result"]["code"] == "followed"
    assert value(answer, "market_move") == pytest.approx(over(NIFTY, "2026-11-06", "2026-11-09"))
    assert value(answer, "gap") == pytest.approx(-1)
    why = "this reaction runs over 2 sessions, from 2026-11-06 to 2026-11-09, and the average stock is worked out for one"
    for name in ("average_move", "excess_vs_average", "median_move", "excess_vs_median"):
        assert gap(answer, name) == ("not_computed", why)
    assert step["state"] == "done"  # nothing is missing that could be there


def test_a_short_session_is_not_read_alone(made_up):
    until = {d: c for d, c in with_muhurat(STOCK, 5).items() if d <= MUHURAT}
    hold(made_up.conn, NIFTYBEES, with_muhurat(NIFTY, 0.3))
    hold(made_up.conn, made_up.key, until)
    made_up.release("2026-09-30", "2026-11-06T18:00:00+05:30")
    run(made_up, datetime(2026, 11, 8, 21, 0, tzinfo=IST))
    result = answers(made_up)["release/2026-09-30/C"]["result"]
    assert (result["status"], result["reason"]) == ("too_recent", "2026-11-08 was a short session, and the one after it is not in yet")


# --- results nothing judges, and a direction that changes ---------------------


@pytest.mark.parametrize("stored, reason", [
    (dict(code="flat"), "profit was about the same, so there is no direction for the price to follow"),
    (dict(code=None, status="not_in_filing", reason="this filing gives only half-year figures"),
     "results quality did not judge these results: this filing gives only half-year figures"),
    (None, "no results-quality answer is stored for this release, so its direction is not known"),
])
def test_results_with_no_direction_show_the_move_and_are_not_judged(made_up, stored, reason):
    hold_all(made_up, jump(7))
    hold_market(made_up.data)
    if stored:
        judge(made_up, **stored)
    step, card = run(made_up)
    answer = answers(made_up)[SUBJECT]
    assert (answer["result"]["status"], answer["result"]["code"], answer["result"]["reason"]) == ("ok", None, reason)
    assert value(answer, "reaction_return") == pytest.approx(7) and value(answer, "excess_vs_average")
    assert gap(answer, "market_vs_results") == gap(answer, "sector_vs_results") == ("not_applicable", reason)
    assert step["said"].endswith("and 0 of those are judged.")
    assert card["tally"].counts == {"not judged": 1}


def test_a_run_with_nothing_new_writes_nothing_and_a_new_direction_is_read(made_up):
    hold_all(made_up, jump(7))
    hold_market(made_up.data)
    judge(made_up, "up")
    assert run(made_up)[0]["added"] == 1
    step, _ = run(made_up)
    assert step["run_id"] is None and step["said"].endswith("Nothing new since the last run.")
    judge(made_up, "down", version="1.0.1")
    step, card = run(made_up)
    assert step["overwritten"] == 1 and card["tally"].counts == {"opposed": 1}


# --- what is not there --------------------------------------------------------


def made_before_this_window(data_dir):
    """The market file as the version before the one-session average left it."""
    market = MarketFile.write(data_dir)
    market.conn.execute("DELETE FROM average WHERE window = 1")
    market.set_meta("averages_from", "average-stock/1 windows 5,10,21,42,63 over 0")
    market.conn.execute("COMMIT")
    market.close()


def test_a_market_file_made_before_the_one_session_average(made_up):
    hold_all(made_up)
    hold_market(made_up.data)
    made_up.run(vm.CHECK)
    made_before_this_window(made_up.data)
    step, _ = run(made_up)
    why = "market.sqlite was made before the average over 1 session was added; load NSE's daily files again"
    assert (step["state"], step["reason"]) == ("partial", f"the average and the median stock are not available: {why}")
    answer = answers(made_up)[SUBJECT]
    assert gap(answer, "average_move") == gap(answer, "excess_vs_median") == ("unavailable", why)
    assert value(answer, "excess_vs_market") and value(answer, "excess_vs_sector_index")
    # Against the market asks for no such window: the same file is whole to it, and its answers stand.
    assert made_up.run(vm.CHECK)["run_id"] is None


def test_without_a_market_file_or_a_sector_index_the_nifty_still_stands(made_up):
    hold(made_up.conn, NIFTYBEES, NIFTY)
    hold(made_up.conn, made_up.key, STOCK)
    step, _ = run(made_up)
    assert step["state"] == "partial"
    assert step["reason"] == ("the average and the median stock are not available: NSE's daily files for the whole market are not "
                              "loaded on this computer; no prices are held for its sector's index, Nifty IT")
    answer = answers(made_up)[SUBJECT]
    assert gap(answer, "sector_index_move")[0] == gap(answer, "sector_vs_results")[0] == "not_computed"
    assert value(answer, "excess_vs_market") == pytest.approx(over(STOCK, BEFORE, BOUGHT) - over(NIFTY, BEFORE, BOUGHT))


def test_a_release_its_later_sessions_are_not_in_for(made_up):
    hold_all(made_up)
    made_up.release("2026-09-30", "2026-12-24T18:00:00+05:30")
    made_up.release("2026-10-31", "2026-12-29T18:00:00+05:30")
    run(made_up)
    found = answers(made_up)
    assert value(found["release/2026-09-30/C"], "reaction_session") == "2026-12-25"
    assert gap(found["release/2026-09-30/C"], "reaction_5session") == ("too_recent", "needs 5 sessions from 2026-12-25, and 3 are in")
    latest = found["release/2026-10-31/C"]["result"]
    assert (latest["status"], latest["reason"]) == ("too_recent", "the prices held end on 2026-12-29, before a session had closed on this release")


def test_prices_that_stop_or_start_about_the_release(made_up):
    hold_all(made_up, {d: c for d, c in STOCK.items() if "2026-07-20" <= d <= "2026-08-04"})
    made_up.release("2026-03-31", "2026-07-17T19:00:00+05:30")  # its first session is the first price held
    made_up.release("2025-12-31", "2026-02-13T19:00:00+05:30")
    made_up.release("2025-09-30", None)
    run(made_up)
    found = answers(made_up)
    assert gap(found[SUBJECT], "reaction_5session") == ("unavailable", (
        "the prices held for this company end on 2026-08-04 while the market's go on: it stopped trading, or its prices need pulling again"))
    assert gap(found[SUBJECT], "runup10") == ("before_price_history", "needs 10 sessions before 2026-07-30, and the prices held start on 2026-07-20")
    why = {s: (a["result"]["status"], a["result"]["reason"]) for s, a in found.items()}
    assert why["release/2026-03-31/C"] == ("before_price_history", "the prices held for this company start on 2026-07-20, with no close before this release")
    assert why["release/2025-12-31/C"] == ("before_price_history", "the prices held for this company start on 2026-07-20")
    assert why["release/2025-09-30/C"] == ("unavailable", "the store holds no release time for this filing")


def test_a_last_close_from_days_before_has_no_one_session_average(made_up):
    hold_all(made_up, {d: c for d, c in STOCK.items() if d not in ("2026-07-29", BEFORE)})
    hold_market(made_up.data)
    run(made_up)
    answer = answers(made_up)[SUBJECT]
    assert value(answer, "last_close_before") == "2026-07-28"
    assert value(answer, "market_move") == pytest.approx(over(NIFTY, "2026-07-28", BOUGHT))
    assert gap(answer, "average_move")[1].startswith("this reaction runs over 3 sessions")


def test_what_stops_the_check(made_up):
    assert run(made_up)[0]["reason"] == "no day prices are held for this company"
    hold(made_up.conn, made_up.key, STOCK)
    step, card = run(made_up)
    assert (step["state"], step["reason"]) == ("cant_run", "no day prices are held for NIFTYBEES (the Nifty 50 fund)")
    assert card["releases"] == []


# --- the studies' answers -----------------------------------------------------


@pytest.fixture
def nazara(store, data_dir):
    """A seed company, with made-up prices for the Nifty; `run` runs the check over the ones it is given."""
    cid = company(store, "NAZARA")
    days = weekdays("2024-06-03", "2026-12-29")
    hold(store, NIFTYBEES, rising(0.0005, days))

    def run_over(first):
        hold(store, company_instrument(store, cid), {d: c for d, c in rising(0.002, days).items() if d >= first})
        return run_checks(store, cid, data_dir, checks=[pr.CHECK], clock=lambda: CLOCK, now=lambda: CLOCK.isoformat()).snapshot()["steps"][0]

    return cid, run_over


def by_version(conn, cid):
    found = {}
    for a in read.answers(conn, cid, "price_reaction"):
        found.setdefault(a["result"]["version"], []).append(a)
    return found


def test_a_studys_answer_goes_into_the_history_with_what_only_it_measured(store, nazara):
    cid, run_over = nazara
    step = run_over("2024-06-03")
    assert step["kept"] > 0 and "1.0.0" in by_version(store, cid)
    kept = {k["subject"]: k for k in read.history(store, cid, "price_reaction")[0]["kept"]}
    last = kept["release/2026-09-30/C"]
    assert last["code"] == "ignored" and last["why"] == "check_version"
    assert {"india_vix", "market_breadth", "market_gate"} <= set(last["measures"])
    now = {a["result"]["subject"]: a for a in read.answers(store, cid, "price_reaction")}["release/2026-09-30/C"]
    assert not {"india_vix", "market_breadth", "market_gate", "sector_move"} & set(now["measures"])


def test_a_studys_answer_stays_where_these_prices_do_not_reach(store, nazara):
    cid, run_over = nazara
    judged = {a["result"]["subject"] for a in read.answers(store, cid, "price_reaction") if a["result"]["status"] == "ok"}
    step = run_over("2026-06-01")
    left = {a["result"]["subject"] for a in by_version(store, cid)["study:results-reaction-18-v4-forward"]}
    assert left and left <= judged and all(s < "release/2026-06" for s in left)
    assert step["state"] == "partial" and f"{len(left)} releases keep the studies' answer, because the prices held" in step["reason"]


def test_a_studys_judgement_is_not_written_over_by_results_nothing_judges(store, nazara):
    cid, run_over = nazara
    with store:
        store.execute("UPDATE result SET status = 'unavailable', code = NULL, reason = 'no earlier quarter'"
                      " WHERE company_id = ? AND check_id = 'results_quality' AND subject = 'release/2026-09-30/C'", (cid,))
    step = run_over("2024-06-03")
    left = by_version(store, cid)["study:results-reaction-18-v4-forward"]
    assert [(a["result"]["subject"], a["result"]["code"]) for a in left] == [("release/2026-09-30/C", "ignored")]
    assert "1 release keeps the studies' answer, because results quality did not judge these results: no earlier quarter" in step["reason"]


def test_it_runs_second_in_the_reports_order():
    assert list(registered())[:2] == ["results_quality", "price_reaction"]
    assert pr.SHORT_SESSIONS == {d for d in pr.SHORT_SESSIONS if "2018-01-01" <= d <= "2026-12-31"} and len(pr.SHORT_SESSIONS) == 11
