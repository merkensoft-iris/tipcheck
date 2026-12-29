"""The top-up and re-pull rule, edge by edge."""

from __future__ import annotations

import gzip
import json
import threading
from datetime import date

import pytest

from upstoxday import NIFTY_50, RefreshFailed, RefreshRunning, company_instrument, folder_name
from upstoxday.refresh import HISTORY_START, OVERLAP_SESSIONS, PRICE_TOLERANCE, ranges
from upstoxtest import KEY, OLD_ISIN_KEY, Clock, answer, refusal, weekdays


def fail(desk, kind: str) -> str:
    """Refresh, expect it to fail as `kind` with the current series untouched; the words."""
    before = desk.current(), desk.rows("SELECT * FROM price_bar"), desk.rows("SELECT * FROM price_series")
    with pytest.raises(RefreshFailed) as failed:
        desk.refresh()
    assert failed.value.kind == kind
    after = desk.current(), desk.rows("SELECT * FROM price_bar"), desk.rows("SELECT * FROM price_series")
    assert after == before
    return failed.value.words


# --- the first pull ----------------------------------------------------------


def test_the_first_pull_writes_the_series_its_bars_and_the_answers_as_served(desk):
    desk.upstox.trade(weekdays("2026-12-01", "2026-12-24"))
    done = desk.refresh()
    assert (done.what, done.bars, done.bars_added, done.requests) == ("first_pull", 18, 18, 2)
    assert (done.first_date, done.last_date) == ("2026-12-01", "2026-12-24")
    assert desk.rows("SELECT instrument_key, vendor, interval, adjustment, fetched_at, superseded_by"
                     " FROM price_series") == [
        (KEY, "upstox", "day", "vendor_adjusted", "2026-12-24T21:00:00+05:30", None)]
    assert desk.rows("SELECT * FROM price_bar WHERE session_date = '2026-12-01'") == [
        (done.series_id, "2026-12-01", 99.0, 102.0, 98.0, 100.0, 1000.0)]
    # Each range is its own file, and each file has its source row.
    assert len(desk.files()) == 2
    for locator, sha in desk.rows("SELECT locator, sha256 FROM source WHERE kind = 'upstox_day'"):
        assert locator.startswith("raw/upstox/day/NSE_EQ_INE000A01001/2026-12-24T210000+0530")
        assert json.loads(gzip.decompress((desk.folder / locator).read_bytes()))["status"] == "success"


def test_one_request_never_asks_for_more_than_a_decade(desk):
    desk.upstox.trade(weekdays("2026-12-01", "2026-12-24"))
    desk.refresh()
    assert desk.upstox.calls == [(KEY, "2016-12-25", "2026-12-24"),
                                 (KEY, HISTORY_START.isoformat(), "2016-12-24")]
    assert ranges(date(2010, 1, 1), date(2024, 2, 29))[0] == (date(2014, 3, 1), date(2024, 2, 29))


def test_years_missing_in_the_middle_are_refused(desk):
    desk.upstox.trade(["2005-06-01", "2026-12-24"])
    desk.clock.set("2036-12-24T21:00:00")  # three ranges; the middle one is empty
    desk.upstox.script = [answer([["2036-12-24T00:00:00+05:30", 9, 9, 9, 9, 1, 0]]), answer([]),
                          answer([["2014-06-02T00:00:00+05:30", 9, 9, 9, 9, 1, 0]])]
    with pytest.raises(RefreshFailed, match="before and after"):
        desk.refresh()
    assert desk.rows("SELECT count(*) FROM price_series") == [(0,)]


def test_an_instrument_upstox_has_nothing_for_is_an_absent_source_not_a_series(desk):
    with pytest.raises(RefreshFailed) as failed:
        desk.refresh()
    assert failed.value.kind == "absent"
    assert {outcome for outcome, _ in desk.sources()} == {"absent"}
    assert desk.rows("SELECT count(*) FROM price_series") == [(0,)]


# --- topping up --------------------------------------------------------------


def test_a_top_up_asks_from_the_overlap_and_appends_only_the_new_days(pulled):
    pulled.upstox.trade(["2026-12-28", "2026-12-29"], 101)
    pulled.clock.set("2026-12-29T21:00:00")
    done = pulled.refresh()
    overlap = weekdays("2026-12-01", "2026-12-24")[-OVERLAP_SESSIONS]
    assert pulled.upstox.calls == [(KEY, overlap, "2026-12-29")]
    assert (done.what, done.bars_added, done.added_from, done.added_to, done.bars) == (
        "topped_up", 2, "2026-12-28", "2026-12-29", 20)
    assert done.series_id == pulled.first.series_id
    # A check's digest is over fetched_at, so a series that grew must not look unchanged.
    assert pulled.rows("SELECT last_date, fetched_at FROM price_series") == [
        ("2026-12-29", "2026-12-29T21:00:00+05:30")]


def test_the_same_day_again_asks_nothing_and_writes_nothing(pulled):
    before = pulled.everything()
    assert pulled.refresh().what == "nothing_new"
    assert pulled.upstox.calls == []
    assert pulled.everything() == before


def test_a_day_without_trading_is_recorded_once_and_then_writes_nothing(pulled):
    pulled.clock.set("2026-12-26T21:00:00")  # a Saturday
    assert pulled.refresh().what == "nothing_new"
    assert pulled.sources()[-1][0] == "unchanged"
    before = pulled.everything()
    pulled.clock.set("2026-12-26T22:00:00")
    assert pulled.refresh().what == "nothing_new"
    assert pulled.everything() == before, "the same bytes are neither a new file nor a new row"


def test_a_gap_longer_than_the_overlap_is_filled_in_one_top_up(pulled):
    pulled.upstox.trade(weekdays("2026-12-28", "2027-04-30"), 101)
    pulled.clock.set("2027-04-30T21:00:00")
    done = pulled.refresh()
    assert (done.what, done.requests) == ("topped_up", 1)
    assert done.bars == 18 + len(weekdays("2026-12-28", "2027-04-30"))


# --- today's candle ----------------------------------------------------------


@pytest.mark.parametrize("at,last", [
    ("2026-12-28T10:00:00", "2026-12-24"),
    ("2026-12-28T19:59:59", "2026-12-24"),
    ("2026-12-28T20:00:00", "2026-12-28"),
])
def test_a_session_still_open_is_never_stored_even_if_it_is_served(pulled, at, last):
    unasked = [[f"{day}T00:00:00+05:30", *bar, 0] for day, bar in pulled.upstox.bars.items()]
    unasked.append(["2026-12-28T00:00:00+05:30", 100, 101, 99, 100, 5, 0])
    pulled.upstox.script = [answer(unasked[-11:])]
    pulled.clock.set(at)
    pulled.refresh()
    assert pulled.current()[0][2] == last


def test_the_clock_is_read_in_ist_wherever_it_runs(pulled):
    from datetime import datetime, timezone
    from upstoxday import last_finished_session
    assert last_finished_session(datetime(2026, 12, 28, 14, 29, tzinfo=timezone.utc)) == date(2026, 12, 27)
    assert last_finished_session(datetime(2026, 12, 28, 14, 30, tzinfo=timezone.utc)) == date(2026, 12, 28)


# --- pulling again whole -----------------------------------------------------


def test_a_mismatch_with_no_recorded_split_pulls_a_new_series_and_keeps_the_old_bars(pulled):
    pulled.upstox.split(2)
    pulled.upstox.trade(["2026-12-28"], 50)
    pulled.clock.set("2026-12-28T21:00:00")
    done = pulled.refresh()
    assert (done.what, done.supersedes, done.requests) == ("repulled", pulled.first.series_id, 3)
    assert "prices for 10 of the last 10 stored sessions have changed" in done.reason
    assert pulled.current() == [(done.series_id, "2026-12-01", "2026-12-28")]
    assert pulled.rows("SELECT superseded_by FROM price_series WHERE series_id = ?",
                       pulled.first.series_id) == [(done.series_id,)]
    closes = "SELECT close FROM price_bar WHERE session_date = '2026-12-01' ORDER BY series_id"
    assert pulled.rows(closes) == [(100.0,), (50.0,)]


@pytest.mark.parametrize("kind", ["split", "bonus"])
def test_a_split_since_the_last_pull_pulls_again_though_the_overlap_agrees(pulled, kind):
    pulled.action(kind, "2026-12-28")
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")
    done = pulled.refresh()
    assert done.what == "repulled"
    assert done.reason == f"a {kind} went ex on 2026-12-28, after the last pull"
    pulled.clock.set("2026-12-28T22:00:00")
    assert pulled.refresh().what == "nothing_new", "one split is one re-pull"


def test_a_split_waits_for_its_own_session_to_finish(pulled):
    pulled.action("split", "2026-12-28")
    pulled.clock.set("2026-12-28T10:00:00")
    assert pulled.refresh().what == "nothing_new"
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")
    assert pulled.refresh().what == "repulled"


@pytest.mark.parametrize("kind,ex_date", [
    ("split", "2026-12-24"),     # already ex when the series was pulled
    ("split", "2027-01-15"),     # announced, not yet ex
    ("dividend", "2026-12-28"),  # Upstox does not adjust for it
])
def test_other_corporate_actions_only_top_up(pulled, kind, ex_date):
    pulled.action(kind, ex_date)
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")
    assert pulled.refresh().what == "topped_up"


@pytest.mark.parametrize("change,what", [
    (PRICE_TOLERANCE * 0.8, "topped_up"),
    (0.01, "repulled"),  # one paisa is a real change
])
def test_the_tolerance_is_half_a_paisa(pulled, change, what):
    pulled.upstox.bars["2026-12-22"][3] += change
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")
    assert pulled.refresh().what == what


def test_a_volume_that_differs_alone_is_counted_and_the_stored_bar_stays(pulled):
    pulled.upstox.bars["2026-12-22"][4] = 7
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")
    done = pulled.refresh()
    assert (done.what, done.volume_differences) == ("topped_up", 1)
    assert pulled.rows("SELECT volume FROM price_bar WHERE session_date = '2026-12-22'") == [(1015.0,)]
    assert "volume differs from the stored bar on 1" in pulled.sources()[-1][1]


def test_a_day_that_appears_inside_the_overlap_pulls_again(pulled):
    pulled.upstox.bars["2026-12-20"] = [100, 101, 99, 100, 5]
    pulled.clock.set("2026-12-26T21:00:00")
    done = pulled.refresh()
    assert (done.what, done.bars) == ("repulled", 19)
    assert "now serves 2026-12-20" in done.reason


def test_a_withdrawn_day_pulls_again_once_the_new_history_is_not_shorter(pulled):
    del pulled.upstox.bars["2026-12-22"]
    pulled.clock.set("2026-12-26T21:00:00")
    assert "is shorter (17 sessions, not 18)" in fail(pulled, "short")
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")
    done = pulled.refresh()
    assert (done.what, done.bars) == ("repulled", 18)
    assert "no longer serves 2026-12-22" in done.reason


# --- what may never replace a series -----------------------------------------


def test_an_empty_answer_leaves_the_series_alone(pulled):
    pulled.clock.set("2026-12-28T21:00:00")
    pulled.upstox.script = [answer([])]
    fail(pulled, "absent")
    assert pulled.sources()[-1][0] == "absent"


@pytest.mark.parametrize("dropped,words", [
    (["2026-12-01"], "starts later"),
    (["2026-12-24"], "ends earlier"),
    (["2026-12-02"], "has no 2026-12-02"),
])
def test_a_short_history_never_replaces_a_longer_one(pulled, dropped, words):
    pulled.action("split", "2026-12-25")
    if words != "ends earlier":
        pulled.upstox.trade(["2026-12-28", "2026-12-29"], 101)
    for day in dropped:
        del pulled.upstox.bars[day]
    pulled.clock.set("2026-12-29T21:00:00")
    assert words in fail(pulled, "short")
    assert pulled.sources()[-1][0] == "refused"


def test_a_re_pull_that_fails_part_way_leaves_the_old_series_current(pulled):
    pulled.upstox.split(2)
    pulled.clock.set("2026-12-28T21:00:00")
    pulled.upstox.script = [None, None, refusal(500, "UDAPI100500")]
    fail(pulled, "unavailable")
    assert [outcome for outcome, _ in pulled.sources()][-3:] == ["content", "content", "failed"]
    assert "not used" in pulled.sources()[-2][1]
    assert pulled.refresh().what == "repulled", "the next one starts over and succeeds"


def test_a_write_that_fails_half_way_leaves_nothing(pulled):
    pulled.conn.execute("CREATE TRIGGER full BEFORE INSERT ON price_bar WHEN NEW.session_date ="
                        " '2026-12-23' BEGIN SELECT RAISE(ABORT, 'made up'); END")
    pulled.upstox.split(2)
    pulled.clock.set("2026-12-28T21:00:00")
    before = pulled.current(), pulled.rows("SELECT count(*) FROM price_bar")
    with pytest.raises(Exception, match="made up"):
        pulled.refresh()
    assert (pulled.current(), pulled.rows("SELECT count(*) FROM price_bar")) == before


# --- at the same time, and at all --------------------------------------------


def test_a_second_refresh_of_the_same_instrument_is_turned_away_and_reads_go_on(pulled):
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")
    asked, let_go, done = threading.Event(), threading.Event(), []

    def slow(url, headers):
        asked.set()
        assert let_go.wait(10)
        return pulled.upstox(url, headers)

    first = threading.Thread(target=lambda: done.append(pulled.refresh(fetch=slow)))
    first.start()
    try:
        assert asked.wait(10)
        with pytest.raises(RefreshRunning):
            pulled.refresh()
        assert len(pulled.current()) == 1
        with pulled.conn:  # no transaction is held across the fetch, so another writer gets in
            pulled.conn.execute("UPDATE company SET sector = 'made up'")
    finally:
        let_go.set()
        first.join(10)
    assert done[0].bars_added == 1


def test_a_series_changed_by_another_process_during_the_fetch_is_not_written_over(pulled):
    pulled.upstox.trade(["2026-12-28"], 101)
    pulled.clock.set("2026-12-28T21:00:00")

    def overtaken(url, headers):
        with pulled.conn:
            pulled.conn.execute("UPDATE price_series SET fetched_at = '2026-12-28T20:59:00+05:30'")
        return pulled.upstox(url, headers)

    with pytest.raises(RefreshFailed) as failed:
        pulled.refresh(fetch=overtaken)
    assert failed.value.kind == "overtaken"
    assert pulled.current()[0][2] == "2026-12-24"


def test_a_new_isin_is_a_new_instrument(desk):
    desk.upstox.trade(weekdays("2026-12-01", "2026-12-24"))
    old = desk.refresh(OLD_ISIN_KEY)
    assert company_instrument(desk.conn, 1) == KEY, "the alias with no valid_to"
    new = desk.refresh(KEY)
    assert new.what == "first_pull" and new.supersedes is None
    assert desk.current(OLD_ISIN_KEY)[0][0] == old.series_id


def test_the_index_is_stored_as_upstox_spells_it_in_a_folder_of_its_own(desk):
    desk.upstox.trade(["2026-12-24"])
    assert desk.refresh(NIFTY_50).instrument_key == "NSE_INDEX|Nifty 50"
    assert desk.upstox.calls[0][0] == "NSE_INDEX|Nifty 50"
    assert {path.parent.name for path in desk.files()} == {"NSE_INDEX_Nifty_50"}


@pytest.mark.parametrize("key", ["NSE_EQ|../../x", "NSE_INDEX|Nifty_50", "BSE_EQ|INE000A01001", ""])
def test_other_keys_are_not_taken(key):
    with pytest.raises(ValueError):
        folder_name(key)


def test_it_writes_no_answer_table(pulled):
    for table in ("result", "measure", "result_input", "result_superseded", "check_run"):
        assert pulled.rows(f"SELECT count(*) FROM {table}") == [(0,)]


def test_times_move_with_the_clock_between_requests(desk):
    desk.clock = Clock("2026-12-24T21:00:00", step=3)
    desk.upstox.trade(["2026-12-24"])
    desk.refresh()
    assert len({path.name for path in desk.files()}) == 2
    assert not any("-2.json" in path.name for path in desk.files())
