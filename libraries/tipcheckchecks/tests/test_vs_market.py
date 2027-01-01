"""Against the market, on made-up prices only: every measure against a plain second working of it, and
what a run says for a split, a company with no sector index, no market file, one that ends too early, a
release that is too recent, prices that stop, and a study's answer these prices cannot replace."""

from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from checkstest import company, needs_seed
from checkstest import data_dir, no_network, seeded_template, store  # noqa: F401  (pytest fixtures)
from tipcheckchecks import run_checks
from tipcheckchecks.benchmarks import first_day
from tipcheckchecks.checks import vs_market as vm
from tipcheckmarket import MarketFile
from tipcheckmarket.rule import Session, averages
from tipcheckstore import read
from tipcheckxbrl.run import IST
from upstoxday import NIFTYBEES, SECTOR_INDICES, company_instrument

pytestmark = needs_seed
CLOCK = datetime(2026, 12, 29, 21, 0, tzinfo=IST)  # a Tuesday evening, its session final
NIFTY_IT = SECTOR_INDICES["Information Technology"].key
RELEASED = "2026-07-30T18:05:00+05:30"  # a Thursday evening: bought at Friday's close
BOUGHT = "2026-07-31"


def weekdays(first: str, last: str) -> list[str]:
    day, end, days = date.fromisoformat(first), date.fromisoformat(last), []
    while day <= end:
        if day.weekday() < 5:
            days.append(day.isoformat())
        day += timedelta(days=1)
    return days


DAYS = weekdays("2026-01-01", "2026-12-29")


def rising(daily: float, days=DAYS) -> dict[str, float]:
    return {day: 100 * (1 + daily) ** i for i, day in enumerate(days)}


STOCK, NIFTY, SECTOR = rising(0.002), rising(0.0005), rising(0.001)


def hold(conn, key, closes, fetched_at="2026-12-29T20:30:00+05:30", supersedes=None) -> int:
    """Put made-up closes in the store as a pull would have left them."""
    days = sorted(closes)
    with conn:
        series = conn.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, first_date, last_date, fetched_at)"
            " VALUES (?, 'upstox', 'vendor_adjusted', ?, ?, ?)", (key, days[0], days[-1], fetched_at)).lastrowid
        conn.executemany("INSERT INTO price_bar (series_id, session_date, open, high, low, close, volume)"
                         " VALUES (?, ?, ?, ?, ?, ?, 1)", [(series, d, *[closes[d]] * 4) for d in days])
        if supersedes:
            conn.execute("UPDATE price_series SET superseded_by = ? WHERE series_id = ?", (series, supersedes))
    return series


def hold_market(data_dir, days=DAYS) -> dict[str, dict[str, float]]:
    """A made-up market of five: two ordinary, one that falls by half in a day, one under a rupee, and
    one that stops trading. Its averages are worked out by the library's own rule."""
    closes = {"ALPH": rising(0.003), "BETA": rising(-0.001), "GAMM": rising(0.001), "PENY": rising(0.0), "STOP": rising(0.002)}
    closes["GAMM"] = {d: c / 2 if d >= "2026-08-14" else c for d, c in closes["GAMM"].items()}
    closes["PENY"] = dict.fromkeys(DAYS, 0.55)
    closes["STOP"] = {d: c for d, c in closes["STOP"].items() if d < "2026-08-20"}
    sessions = []
    for day in days:
        names = [name for name in closes if day in closes[name]]
        sessions.append(Session(day, [(f"INE{name}01011", name) for name in names], [round(closes[name][day], 2) for name in names]))
    market = MarketFile.write(data_dir)
    for session in sessions:
        market.put_session(session, "made-up.csv", "0" * 64)
    market.put_averages(averages(sessions, [], []))
    market.conn.execute("COMMIT")
    market.close()
    return closes


@pytest.fixture
def made_up(store, data_dir):
    """A company in Information Technology with one release, and a year of its own, the Nifty's and its
    sector's prices. `also` adds a release; `run` runs the check."""
    with store:
        cid = store.execute("INSERT INTO company (display_name, sector, created_at) VALUES ('MADEUP', 'Information Technology', ?)", (RELEASED,)).lastrowid
        store.execute("INSERT INTO company_alias (company_id, kind, value) VALUES (?, 'isin', 'INE999X01019')", (cid,))

    def release(period_end: str, released_at: str | None, basis="C") -> int:
        with store:
            source = store.execute("INSERT INTO source (kind, locator, fetched_at) VALUES ('nse_results_xbrl', ?, ?)",
                                   (f"made-up/{period_end}/{released_at}", RELEASED)).lastrowid
            return store.execute("INSERT INTO filing (company_id, kind, period_end, period_months, basis, broadcast_at, source_id)"
                                 " VALUES (?, 'results', ?, 3, ?, ?, ?)", (cid, period_end, basis, released_at, source)).lastrowid

    def run(clock=CLOCK):
        step = run_checks(store, cid, data_dir, checks=[vm.CHECK], clock=lambda: clock, now=lambda: clock.isoformat()).snapshot()["steps"][0]
        return step, read.card_vs_market(store, cid)

    release("2026-06-30", RELEASED)
    return SimpleNamespace(conn=store, id=cid, key=company_instrument(store, cid), release=release, run=run, data=data_dir)


def hold_all(m, stock=STOCK, **kw):
    hold(m.conn, NIFTYBEES, NIFTY)
    hold(m.conn, NIFTY_IT, SECTOR)
    return hold(m.conn, m.key, stock, **kw)


def value(answer, name):
    m = answer["measures"][name]
    assert m["status"] == "ok", (name, m["status"], m["reason"])
    return m["text"] if m["value"] is None else m["value"]


def gap(answer, name):
    m = answer["measures"][name]
    assert m["value"] is None and m["text"] is None
    return m["status"], m["reason"]


def move(closes, window, bought=BOUGHT):
    return 100 * (closes[DAYS[DAYS.index(bought) + window]] / closes[bought] - 1)


# --- the numbers --------------------------------------------------------------


def test_every_measure_agrees_with_a_plain_second_working_of_it(made_up):
    hold_all(made_up)
    market = hold_market(made_up.data)
    step, card = made_up.run()
    assert (step["state"], step["reason"]) == ("done", None)
    assert step["said"] == "1 of 1 results since 2018 followed for a month and 1 for three, in the prices held to 2026-12-29."
    answer = card["followed"]
    assert answer["result"]["subject"] == "release/2026-06-30/C" and answer["result"]["version"] == "1.0.0"
    assert (value(answer, "fwd_bought"), value(answer, "sector_index")) == (BOUGHT, "Nifty IT")
    for window in (5, 10, 21, 42, 63):
        sold = DAYS[DAYS.index(BOUGHT) + window]
        stock = move(STOCK, window)
        gamma_in = sold < "2026-08-14"  # left out once its unexplained fall is inside the window
        stop = market["STOP"]
        returns = [move(market["ALPH"], window), move(market["BETA"], window),
                   100 * (stop.get(sold, stop["2026-08-19"]) / stop[BOUGHT] - 1)]
        returns += [move(market["GAMM"], window)] if gamma_in else []
        beside = {"nb": move(NIFTY, window), "sec": move(SECTOR, window),
                  "avg": statistics.fmean(returns), "med": statistics.median(returns)}
        assert value(answer, f"fwd{window}_end") == sold
        assert value(answer, f"fwd{window}_ret") == pytest.approx(stock)
        for name, other in beside.items():
            assert value(answer, f"fwd{window}_{name}") == pytest.approx(other, abs=0.02), (window, name)
            assert value(answer, f"fwd{window}_x_{name}") == pytest.approx(stock - other, abs=0.02)
        assert [value(answer, f"fwd{window}_avg_{k}") for k in ("stocks", "unexplained", "under_1")] == [3 + gamma_in, 1 - gamma_in, 1]
    assert {k: (t.counts["beat"], t.total) for k, t in card["against"][21].items()} == {k: (1, 1) for k in ("nb", "sec", "avg", "med")}


@pytest.mark.parametrize("released, day", [
    ("2026-07-30T15:29:59+05:30", "2026-07-30"), ("2026-07-30T15:30:00+05:30", "2026-07-31"),
    ("2026-07-30T00:01:00+05:30", "2026-07-30"), ("2026-07-31T19:00:00+05:30", "2026-08-01"),
    ("2026-07-30T09:59:00+00:00", "2026-07-30"),
])
def test_a_release_is_bought_at_the_first_close_after_it(released, day):
    assert first_day(released) == day


def test_a_release_on_a_friday_evening_is_bought_on_monday(made_up):
    hold_all(made_up)
    made_up.release("2026-03-31", "2026-05-15T19:00:00+05:30")
    _, card = made_up.run()
    answers = {a["result"]["subject"]: a for a in read.answers(made_up.conn, made_up.id, "vs_market")}
    assert value(answers["release/2026-03-31/C"], "fwd_bought") == "2026-05-18"
    assert len(answers) == 2 and card["app"] == 2 and card["studies"] == 0


def test_where_a_result_was_filed_again_the_first_filing_is_the_release(made_up):
    hold_all(made_up)
    made_up.release("2026-06-30", "2026-09-01T18:00:00+05:30")
    _, card = made_up.run()
    assert value(card["latest"], "fwd_bought") == BOUGHT


# --- what is not there --------------------------------------------------------


def test_without_the_market_file_the_nifty_and_the_sector_still_stand(made_up):
    hold_all(made_up)
    step, card = made_up.run()
    assert step["state"] == "partial"
    assert step["reason"] == ("the average and the median stock are not available: NSE's daily files for the whole market "
                              "are not loaded on this computer")
    for name in ("avg", "x_avg", "med", "x_med"):
        assert gap(card["followed"], f"fwd21_{name}") == (
            "unavailable", "NSE's daily files for the whole market are not loaded on this computer")
    assert value(card["followed"], "fwd21_x_nb") == pytest.approx(move(STOCK, 21) - move(NIFTY, 21))
    assert value(card["followed"], "fwd21_x_sec") == pytest.approx(move(STOCK, 21) - move(SECTOR, 21))
    assert card["against"][21]["avg"].total == 0
    assert not (made_up.data / "market.sqlite").exists()  # it is read, never made

    hold_market(made_up.data)  # and once it is there the same release is worked out again, in place
    step, card = made_up.run()
    assert (step["state"], step["overwritten"], step["kept"]) == ("done", 1, 0)
    assert value(card["followed"], "fwd21_avg_stocks") == 3
    step, _ = made_up.run()
    assert step["run_id"] is None and step["said"].endswith("Nothing new since the last run.")


def test_a_market_file_that_ends_before_the_window_does(made_up):
    hold_all(made_up)
    hold_market(made_up.data, [d for d in DAYS if d <= "2026-09-15"])
    _, card = made_up.run()
    answer = card["followed"]
    assert value(answer, "fwd21_avg_stocks") == 3
    assert gap(answer, "fwd63_avg") == ("unavailable", "NSE's daily files held here end on 2026-09-15, before 63 sessions had passed")
    assert gap(answer, "fwd63_x_med")[0] == "unavailable"
    assert value(answer, "fwd63_x_nb") == pytest.approx(move(STOCK, 63) - move(NIFTY, 63))


def test_a_market_file_that_cannot_be_read_says_so(made_up):
    hold_all(made_up)
    made_up.data.mkdir(exist_ok=True)
    (made_up.data / "market.sqlite").write_bytes(b"not a database at all" * 100)
    step, card = made_up.run()
    assert step["state"] == "partial" and "market.sqlite cannot be read" in step["reason"]
    assert gap(card["followed"], "fwd21_avg")[0] == "unavailable"


def test_a_session_the_two_count_differently_is_not_compared(made_up):
    hold_all(made_up)
    hold_market(made_up.data, [d for d in DAYS if d != "2026-08-05"])
    _, card = made_up.run()
    assert gap(card["followed"], "fwd21_avg") == (
        "unavailable", "NSE's daily files count the 21 sessions to 2026-09-01, and the prices held to 2026-08-31")


@pytest.mark.parametrize("sector, status, why", [
    ("Capital Goods", "not_applicable", "no NSE index of its whole sector, Capital Goods, is followed here"),
    (None, "unavailable", "the store holds no sector for this company"),
])
def test_a_company_with_no_sector_index_says_so(made_up, sector, status, why):
    hold_all(made_up)
    hold_market(made_up.data)
    with made_up.conn:
        made_up.conn.execute("UPDATE company SET sector = ? WHERE company_id = ?", (sector, made_up.id))
    step, card = made_up.run()
    assert step["state"] == "done"  # nothing is missing that could be there
    assert gap(card["followed"], "fwd21_sec") == gap(card["followed"], "fwd21_x_sec") == (status, why)
    assert "sector_index" not in card["followed"]["measures"]
    assert value(card["followed"], "fwd21_x_nb") and card["against"][21]["sec"].total == 0


def test_a_sector_index_with_no_prices_is_a_part_missing(made_up):
    hold(made_up.conn, NIFTYBEES, NIFTY)
    hold(made_up.conn, made_up.key, STOCK)
    hold_market(made_up.data)
    step, card = made_up.run()
    assert (step["state"], step["reason"]) == ("partial", "no prices are held for its sector's index, Nifty IT")
    assert gap(card["followed"], "fwd21_sec")[0] == "not_computed"


def test_a_release_inside_the_last_21_sessions_is_too_recent(made_up):
    hold_all(made_up)
    hold_market(made_up.data)
    made_up.release("2026-09-30", "2026-12-15T18:00:00+05:30")
    step, card = made_up.run()
    assert step["said"].startswith("1 of 2 results since 2018 followed for a month")
    latest = card["latest"]
    assert (latest["result"]["status"], latest["result"]["reason"]) == ("too_recent", "needs 21 sessions after 2026-12-16, and 9 are in")
    assert value(latest, "fwd5_x_nb") and gap(latest, "fwd10_avg")[0] == "too_recent"
    assert card["followed"]["result"]["subject"] == "release/2026-06-30/C"
    assert [(g["subject"], g["status"]) for g in card["gaps"]] == [("release/2026-09-30/C", "too_recent")]
    assert card["windows"][21].total == 1


def test_a_release_no_session_has_followed_yet(made_up):
    hold_all(made_up)
    made_up.release("2026-09-30", "2026-12-29T18:00:00+05:30")
    _, card = made_up.run()
    assert card["latest"]["result"]["status"] == "too_recent"
    assert card["latest"]["result"]["reason"] == "the prices held end on 2026-12-29, before a session had closed on this release"


def test_prices_that_stop_inside_the_window(made_up):
    hold_all(made_up, {d: c for d, c in STOCK.items() if d <= "2026-08-20"})
    hold_market(made_up.data)
    _, card = made_up.run()
    why = ("the prices held for this company end on 2026-08-20 while the market's go on: it stopped trading, or its "
           "prices need pulling again")
    answer = card["latest"]
    assert (answer["result"]["status"], answer["result"]["reason"]) == ("unavailable", why)
    assert value(answer, "fwd10_x_nb")  # the sessions it did trade are still read
    assert gap(answer, "fwd21_ret") == gap(answer, "fwd21_x_avg") == ("unavailable", why)
    assert value(answer, "fwd21_nb") == pytest.approx(move(NIFTY, 21)) and card["followed"] is None


def test_a_day_the_stock_did_not_trade_takes_its_last_price(made_up):
    sold = DAYS[DAYS.index(BOUGHT) + 21]
    hold_all(made_up, {d: c for d, c in STOCK.items() if d != sold})
    _, card = made_up.run()
    assert value(card["followed"], "fwd21_end") == sold
    assert value(card["followed"], "fwd21_ret") == pytest.approx(move(STOCK, 20))


def test_a_stock_that_does_not_trade_after_its_release_is_not_bought(made_up):
    hold_all(made_up, {d: c for d, c in STOCK.items() if not "2026-07-30" < d < "2026-08-20"})
    _, card = made_up.run()
    assert card["latest"]["result"]["reason"] == "this company did not trade in the 5 sessions after this release"


def test_a_release_before_the_prices_start_and_one_with_no_time(made_up):
    hold_all(made_up, {d: c for d, c in STOCK.items() if d >= "2026-07-01"})
    made_up.release("2026-03-31", "2026-05-15T19:00:00+05:30")
    made_up.release("2025-12-31", None)
    _, card = made_up.run()
    assert [(g["subject_date"], g["status"], g["reason"]) for g in card["gaps"]] == [
        ("2025-12-31", "unavailable", "the store holds no release time for this filing"),
        ("2026-03-31", "before_price_history", "the prices held for this company start on 2026-07-01")]


# --- splits, and prices pulled again ------------------------------------------


def split(m, ex_date):
    with m.conn:
        source = m.conn.execute("INSERT INTO source (kind, locator, fetched_at) VALUES ('nse_ca_list', ?, ?)", (ex_date, RELEASED)).lastrowid
        m.conn.execute("INSERT INTO corporate_action (company_id, ex_date, kind, ratio_num, ratio_den, source_id)"
                       " VALUES (?, ?, 'split', 2, 1, ?)", (m.id, ex_date, source))


def test_a_split_inside_a_window_moves_nothing_once_the_prices_are_pulled_again(made_up):
    before = hold_all(made_up, {d: c for d, c in STOCK.items() if d <= "2026-09-10"}, fetched_at="2026-09-10T20:30:00+05:30")
    hold_market(made_up.data)
    clock = datetime(2026, 9, 10, 21, 0, tzinfo=IST)
    step, card = made_up.run(clock)
    assert step["state"] == "done"
    month = value(card["followed"], "fwd21_x_avg")
    assert gap(card["followed"], "fwd63_ret")[0] == "too_recent"

    split(made_up, "2026-09-14")
    step, card = made_up.run()
    assert step["state"] == "cant_run" and step["reason"] == "a split went ex on 2026-09-14, after the last price pull"
    assert value(card["followed"], "fwd21_x_avg") == month  # the stored answer stays

    hold(made_up.conn, made_up.key, {d: c / 2 for d, c in STOCK.items()}, supersedes=before)
    step, card = made_up.run()
    assert (step["state"], step["kept"]) == ("done", 1)
    assert value(card["followed"], "fwd21_x_avg") == pytest.approx(month)
    assert value(card["followed"], "fwd63_ret") == pytest.approx(move(STOCK, 63))
    assert read.history(made_up.conn, made_up.id, "vs_market")[0]["kept"][0]["why"] == "ca_adjustment"


def test_todays_bar_is_not_read_before_the_session_is_final(made_up):
    hold_all(made_up)
    step, _ = made_up.run(datetime(2026, 12, 29, 16, 0, tzinfo=IST))
    assert step["said"].endswith("in the prices held to 2026-12-28.")


# --- when it cannot run, and the studies' answers ------------------------------


def test_what_stops_the_check(made_up):
    step, _ = made_up.run()
    assert (step["state"], step["reason"]) == ("cant_run", "no day prices are held for this company")
    hold(made_up.conn, made_up.key, STOCK)
    step, card = made_up.run()
    assert (step["state"], step["reason"]) == ("cant_run", "no day prices are held for NIFTYBEES (the Nifty 50 fund)")
    assert card["latest"] is None
    with made_up.conn:
        made_up.conn.execute("DELETE FROM filing WHERE company_id = ?", (made_up.id,))
    assert made_up.run()[0]["reason"] == "no results filing since 2018 is listed for this company"
    with made_up.conn:
        made_up.conn.execute("DELETE FROM company_alias WHERE company_id = ?", (made_up.id,))
    assert made_up.run()[0]["reason"] == "the store has no current ISIN for this company"


def test_a_studys_answer_is_kept_in_the_history_or_left_where_these_prices_cannot_follow(store, data_dir):
    nazara = company(store, "NAZARA")
    studied = [a["result"]["subject"] for a in read.answers(store, nazara, "vs_market") if a["result"]["status"] == "ok"]
    assert len(studied) >= 3
    hold(store, NIFTYBEES, rising(0.0005, weekdays("2013-01-01", "2026-12-29")))
    hold(store, company_instrument(store, nazara), {d: c for d, c in STOCK.items() if d >= "2026-06-01"})
    step = run_checks(store, nazara, data_dir, checks=[vm.CHECK], clock=lambda: CLOCK, now=lambda: CLOCK.isoformat()).snapshot()["steps"][0]
    card = read.card_vs_market(store, nazara)
    versions = {a["result"]["subject"]: a["result"]["version"] for a in read.answers(store, nazara, "vs_market")}
    left = [s for s in studied if versions[s] != "1.0.0"]
    assert left and card["studies"] == len(left) and card["app"] == len(versions) - len(left)
    assert all(read.answers(store, nazara, "vs_market", subject_like=s)[0]["result"]["status"] == "ok" for s in left)
    assert step["state"] == "partial" and "the studies' answer" in step["reason"] and "start on 2026-06-01" in step["reason"]
