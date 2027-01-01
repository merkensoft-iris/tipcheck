"""Breakouts and base, on made-up prices only: the rule against a plain second writing of it, every
state the card can show, what is stored for one breakout, and what a run does when prices are missing,
too short, thin, pulled before a split, pulled again or not finished for the day."""

from __future__ import annotations

import random
import statistics
from datetime import date, datetime, timedelta

import pytest

from checkstest import company, needs_seed
from checkstest import data_dir, no_network, seeded_template, store  # noqa: F401  (pytest fixtures)
from tipcheckchecks import run_checks
from tipcheckchecks.checks import breakouts as bo
from tipcheckstore import read
from tipcheckxbrl.run import IST
from upstoxday.instruments import NIFTYBEES, company_instrument

pytestmark = needs_seed
CLOCK = datetime(2026, 12, 29, 21, 0, tzinfo=IST)  # a Tuesday evening, its session final
LAST = date(2026, 12, 29)
BASE = [98.0, 96.0, 99.0, 97.0] * 10  # highs to 99.5, lows from 95.5: 4.2% deep, no drift
TOP, BOTTOM = 99.5, 95.5


def weekdays(n: int, last: date = LAST) -> list[str]:
    days = []
    while len(days) < n:
        if last.weekday() < 5:
            days.append(last.isoformat())
        last -= timedelta(days=1)
    return days[::-1]


def made_up(closes, *, volume=2e6, last=LAST) -> list[bo.Bar]:
    return [bo.Bar(d, c, c + 0.5, c - 0.5, c, volume, c * volume) for d, c in zip(weekdays(len(closes), last), closes)]


def hold(conn, key, bars, fetched_at="2026-12-29T20:30:00+05:30", supersedes=None) -> int:
    """Put made-up bars in the store as a pull would have left them."""
    with conn:
        series = conn.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, first_date, last_date, fetched_at)"
            " VALUES (?, 'upstox', 'vendor_adjusted', ?, ?, ?)", (key, bars[0].day, bars[-1].day, fetched_at)).lastrowid
        conn.executemany("INSERT INTO price_bar VALUES (?,?,?,?,?,?,?)",
                         [(series, b.day, b.open, b.high, b.low, b.close, b.volume) for b in bars])
        if supersedes:
            conn.execute("UPDATE price_series SET superseded_by = ? WHERE series_id = ?", (series, supersedes))
    return series


def check(conn, data_dir, symbol="NAZARA", clock=CLOCK):
    cid = company(conn, symbol)
    step = run_checks(conn, cid, data_dir, checks=[bo.CHECK], clock=lambda: clock,
                      now=lambda: clock.isoformat()).snapshot()["steps"][0]
    return step, read.card_breakouts(conn, cid)


def state_of(conn, data_dir, closes, **kw):
    hold(conn, company_instrument(conn, company(conn, "NAZARA")), made_up(closes, **kw))
    step, card = check(conn, data_dir)
    assert step["state"] == "done", step
    return card


# --- the rule ---------------------------------------------------------------


def plainly(bars):
    """The rule written again as it is said, with nothing shared and nothing made fast."""
    out, floor = [], 0
    for t in range(len(bars)):
        before = bars[max(0, t - 50):t]
        if len(before) < 30 or statistics.median(b.value for b in before) < 1e8:
            continue
        for n in range(60, 14, -1):
            if t - n < floor:
                continue
            base = bars[t - n:t]
            top, bottom = max(b.high for b in base), min(b.low for b in base)
            slope = statistics.linear_regression(range(n), [b.close for b in base]).slope
            if (top - bottom) / bottom <= 0.12 and abs(slope * (n - 1)) / statistics.fmean(b.close for b in base) <= 0.04:
                if bars[t].close > top and bars[t - 1].close <= top:
                    out.append((bars[t].day, n, top, bottom))
                    floor = t
                break
    return out


def test_the_rule_agrees_with_a_plain_second_writing_of_it():
    total = 0
    for seed in range(8):
        rng, price, closes = random.Random(seed), 100.0, []
        for _ in range(500):
            price *= 1 + rng.gauss(0.0004, 0.011)
            closes.append(price)
        bars = [bo.Bar(d, c, c * (1 + rng.random() / 90), c * (1 - rng.random() / 90), c, 1.0, rng.choice((0.9e8, 1.4e8, 2e8)))
                for d, c in zip(weekdays(500), closes)]
        found = [(bars[b.at].day, b.base.sessions, b.base.top, b.base.bottom) for b in bo.find_breakouts(bars)]
        assert found == plainly(bars)
        total += len(found)
    assert total > 20


def test_the_edges_of_a_base():
    def base(closes):
        bars = made_up(closes)
        return bo.find_base(bars, len(bars), 0)

    assert base(BASE[:14]) is None and base(BASE[:15]).sessions == 15
    assert base(BASE * 2).sessions == 60  # the longest, and never more than 60
    assert base([100.0, 112.0] * 10) is None  # 13% deep
    assert base([100 + i * 0.3 for i in range(20)]) is None  # shallow, but it climbs 5.5%
    assert bo.find_base(made_up(BASE), 40, 20).sessions == 20  # not from before the last breakout
    assert base(BASE).depth_pct == pytest.approx(100 * (TOP - BOTTOM) / BOTTOM)


def test_a_missed_week_or_an_unexplained_jump_starts_a_new_series():
    bars = made_up(BASE)
    assert [len(r) for r in bo.split_series(bars)] == [40]
    assert [len(r) for r in bo.split_series(bars[:10] + bars[17:])] == [10, 23]
    assert [len(r) for r in bo.split_series(made_up([100.0] * 20 + [50.0] * 20))] == [20, 20]


# --- the states -------------------------------------------------------------


def test_in_a_base(store, data_dir):
    card = state_of(store, data_dir, BASE)
    state = card["state"]
    assert (state["result"]["code"], state["result"]["subject_date"]) == ("in_base", "2026-12-29")
    assert state["measures"]["range_top"]["value"] == TOP and state["measures"]["range_bottom"]["value"] == BOTTOM
    assert state["measures"]["range_sessions"]["value"] == 40
    assert (card["count"], card["finished"]) == (0, 0)
    assert card["chart"]["base"] == {"start": weekdays(40)[0], "end": "2026-12-29", "top": TOP, "bottom": BOTTOM}
    assert card["chart"]["breakout"] is None and len(card["chart"]["closes"]) == 40


def test_broke_out_and_still_holding_is_open_not_failed(store, data_dir):
    card = state_of(store, data_dir, BASE + [103.0, 104.0, 105.0])
    assert card["state"]["result"]["code"] == "holding"
    (row,) = card["breakouts"]
    assert row["result"]["code"] == "open" and row["result"]["subject"] == "breakout/2026-12-25"
    assert row["measures"]["held_20"]["status"] == "too_recent"
    assert row["measures"]["held_20"]["reason"] == "needs 20 sessions after it, and 2 are in"
    assert (card["count"], card["finished"], card["open"], card["held"]) == (1, 0, 1, 0)
    assert card["chart"]["breakout"] == "2026-12-25" and card["chart"]["fell_back"] is None


def test_fell_back_into_the_range(store, data_dir):
    card = state_of(store, data_dir, BASE + [103.0, 101.0, 99.5])  # a close at the top is a fall back
    assert card["state"]["result"]["code"] == "fell_back"
    (row,) = card["breakouts"]
    m = row["measures"]
    assert (m["failed_back"]["text"], m["fail_after"]["value"], m["fail_date"]["text"]) == ("yes", 2, "2026-12-29")
    assert row["result"]["code"] == "open"  # its 20 sessions are not in, so it is counted neither way
    assert card["finished"] == 0
    assert card["chart"]["fell_back"] == "2026-12-29"


def test_none_after_a_breakout_that_held(store, data_dir):
    card = state_of(store, data_dir, BASE + [103.0 * 1.02**i for i in range(25)])
    assert card["state"]["result"]["code"] == "none"
    (row,) = card["breakouts"]
    m = row["measures"]
    assert (row["result"]["code"], m["held_20"]["text"], m["rise_confirmed_5pct"]["text"]) == ("held", "yes", "yes")
    assert m["gain_20s"]["value"] == pytest.approx(100 * (1.02**20 - 1))
    assert (card["held"], card["finished"]) == (1, 1)
    assert card["chart"]["base"] is None and card["chart"]["breakout"] is None


def test_held_without_rising_5_percent_is_still_held(store, data_dir):
    card = state_of(store, data_dir, BASE + [103.0, 102.0] * 11)
    row = card["breakouts"][0]
    assert (row["result"]["code"], row["measures"]["rise_confirmed_5pct"]["text"]) == ("held", "no")


def test_a_company_with_no_breakout(store, data_dir):
    card = state_of(store, data_dir, [200 * 0.985**i for i in range(80)], volume=1e7)
    assert (card["state"]["result"]["code"], card["count"], card["breakouts"]) == ("none", 0, [])


# --- one breakout's numbers -------------------------------------------------


def test_the_measures_keep_the_catalogues_names_and_units(store, data_dir):
    closes = BASE + [103.0] + [103.0 + i * 0.1 for i in range(1, 30)]
    nifty = made_up([200.0 + i for i in range(len(closes))])
    hold(store, NIFTYBEES, nifty)
    m = state_of(store, data_dir, closes)["breakouts"][0]["measures"]
    assert m["depth"]["value"] == pytest.approx(100 * (TOP - BOTTOM) / BOTTOM)
    assert m["median_value_50d"]["value"] == pytest.approx(97.5 * 2e6)
    assert m["volume_ratio_50d"]["value"] == 1
    stock, market = 100 * (105.1 / 103 - 1), 100 * (261 / 240 - 1)
    assert m["from_breakout_21_ret"]["value"] == pytest.approx(stock)
    assert m["from_breakout_21_x_nb"]["value"] == pytest.approx(stock - market)
    assert (m["from_breakout_42_ret"]["status"], m["from_breakout_42_x_nb"]["status"]) == ("too_recent", "too_recent")
    assert m["from_breakout_21_x_sec"]["status"] == "not_computed" and m["from_breakout_21_x_sec"]["value"] is None
    words = store.execute("SELECT description FROM measure_def WHERE name = 'depth'").fetchone()[0]
    assert words == bo.DEPTH_WORDS == "Top to bottom, as a share of the bottom"


def test_without_the_niftys_prices_the_comparison_says_so(store, data_dir):
    m = state_of(store, data_dir, BASE + [103.0] * 30)["breakouts"][0]["measures"]["from_breakout_21_x_nb"]
    assert (m["status"], m["value"], m["reason"]) == ("not_computed", None, "no prices are held for the Nifty (NIFTYBEES)")


def test_an_older_catalogue_is_corrected_by_the_run(store, data_dir):
    with store:
        store.execute("UPDATE measure_def SET description = 'Top to bottom, as a share of the top' WHERE name = 'depth'")
    state_of(store, data_dir, BASE)
    assert store.execute("SELECT description FROM measure_def WHERE name = 'depth'").fetchone()[0] == bo.DEPTH_WORDS


# --- what can be missing ----------------------------------------------------


def test_no_prices_cannot_run_and_leaves_the_studies_answers(store, data_dir):
    step, card = check(store, data_dir)
    assert step["state"] == "cant_run" and "Sign in to Upstox" in step["said"]
    assert (card["run"]["status"], card["run"]["reason"]) == ("cant_run", "no day prices are held for this company")
    assert card["state"] is None and (card["count"], card["held"]) == (16, 6)


def test_too_little_history_is_said_with_its_kind(store, data_dir):
    card = state_of(store, data_dir, BASE[:20])
    assert card["state"]["result"]["status"] == "before_price_history" and card["state"]["result"]["code"] is None
    assert "only 20 sessions" in card["state"]["result"]["reason"]


def test_a_thin_stock_is_outside_the_study_and_gets_no_line_from_it(store, data_dir):
    card = state_of(store, data_dir, BASE + [103.0], volume=1e5)
    assert card["state"]["result"]["status"] == "not_applicable" and card["count"] == 0
    assert "trades too thinly for this check: a median of Rs 1.0 crore" in card["state"]["result"]["reason"]
    assert card["meant_before"]["line"] is None and card["no_edge"] is None
    assert "this one trades less" in card["meant_before"]["none_because"]


def test_a_covered_stock_gets_both_findings_with_their_sample(store, data_dir):
    card = state_of(store, data_dir, BASE)
    assert (card["meant_before"]["line"]["evidence_id"], card["meant_before"]["line"]["n"]) == ("bo-held", 10750)
    assert "-0.06%" in card["no_edge"]["statement"] and card["no_edge"]["n"] == 10750


def test_a_split_since_the_pull_cannot_run(store, data_dir):
    cid = company(store, "NAZARA")
    hold(store, company_instrument(store, cid), made_up(BASE, last=date(2026, 12, 18)), fetched_at="2026-12-18T20:30:00+05:30")
    source = store.execute("SELECT min(source_id) FROM source").fetchone()[0]
    with store:
        store.execute("INSERT INTO corporate_action (company_id, ex_date, kind, source_id) VALUES (?, '2026-12-22', 'split', ?)", (cid, source))
    step, card = check(store, data_dir)
    assert step["state"] == "cant_run" and step["reason"] == "a split went ex on 2026-12-22, after the last price pull"
    assert card["state"] is None
    hold(store, company_instrument(store, cid), made_up(BASE), supersedes=store.execute("SELECT max(series_id) FROM price_series").fetchone()[0])
    assert check(store, data_dir)[0]["state"] == "done"


def test_todays_unfinished_session_is_never_read(store, data_dir):
    hold(store, company_instrument(store, company(store, "NAZARA")), made_up(BASE + [103.0]))
    _, card = check(store, data_dir, clock=CLOCK.replace(hour=15))
    assert card["state"]["result"]["subject_date"] == "2026-12-28" and card["state"]["result"]["code"] == "in_base"
    assert card["chart"]["closes"][-1]["day"] == "2026-12-28" and card["count"] == 0


# --- the store --------------------------------------------------------------


def test_a_second_run_on_the_same_prices_writes_nothing(store, data_dir):
    state_of(store, data_dir, BASE + [103.0] * 30)
    runs = store.execute("SELECT count(*) FROM check_run").fetchone()[0]
    step, _ = check(store, data_dir)
    assert step["run_id"] is None and "Nothing new since the last run." in step["said"]
    assert store.execute("SELECT count(*) FROM check_run").fetchone()[0] == runs


def test_a_study_answer_for_the_same_day_is_superseded_by_version_and_the_rest_counted_apart(store, data_dir):
    cid = company(store, "NAZARA")
    day = store.execute("SELECT subject_date FROM result WHERE company_id = ? AND check_id = 'breakouts'"
                        " ORDER BY subject_date DESC LIMIT 1", (cid,)).fetchone()[0]
    hold(store, company_instrument(store, cid), made_up(BASE + [103.0], last=date.fromisoformat(day)))
    _, card = check(store, data_dir)
    assert [r["result"]["subject"] for r in card["breakouts"]] == [f"breakout/{day}"]
    assert (card["count"], card["earlier"]["count"]) == (1, 15)
    kept = read.history(store, cid, "breakouts")[0]["kept"]
    assert [(k["subject"], k["why"], k["current_code"]) for k in kept] == [(f"breakout/{day}", "check_version", "open")]


def test_a_breakout_the_new_prices_no_longer_show_is_withdrawn_in_words(store, data_dir):
    key = company_instrument(store, company(store, "NAZARA"))
    first = hold(store, key, made_up(BASE + [103.0, 104.0]))
    assert check(store, data_dir)[1]["count"] == 1
    hold(store, key, made_up(BASE + [98.0, 97.0]), supersedes=first)
    _, card = check(store, data_dir)
    assert (card["count"], card["state"]["result"]["code"]) == (0, "in_base")
    row = store.execute("SELECT status, reason FROM result WHERE subject = 'breakout/2026-12-28' AND check_id = 'breakouts'"
                        " AND company_id = ?", (company(store, "NAZARA"),)).fetchone()
    assert tuple(row) == ("not_applicable", "no breakout on this day in the prices as they now stand")


def test_breakouts_before_2018_are_not_this_checks(store, data_dir):
    card = state_of(store, data_dir, BASE + [103.0] * 30, last=date(2017, 12, 29))
    assert card["count"] == 0 and card["state"]["result"]["subject_date"] == "2017-12-29"
