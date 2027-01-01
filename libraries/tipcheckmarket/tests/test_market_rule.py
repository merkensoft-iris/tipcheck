"""The rule, a made-up market at a time. Each window here is 2 sessions unless it says otherwise."""

from __future__ import annotations

import pytest

from markettest import changed, isin, listed, sessions
from tipcheckmarket.rule import Report, averages

FLAT = [100.0] * 5


def first(closes, actions=(), changes=(), isins=None, window=2, report=None):
    """The average for shares bought on the first day."""
    return next(averages(sessions(closes, isins), actions, changes, (window,), report))


def test_every_share_counts_the_same_and_the_median_is_the_one_in_the_middle():
    got = first({"ALPHA": [100, 105, 110.0], "BETA": [5000, 4900, 4500.0], "GAMMA": [20, 23, 26.0]})
    assert got.average == pytest.approx((10 - 10 + 30) / 3)
    assert got.median == pytest.approx(10)
    assert (got.bought, got.sold, got.window) == ("2024-07-01", "2024-07-03", 2)
    assert (got.stocks, got.unexplained, got.under_one_rupee, got.on_last_price) == (3, 0, 0, 0)


def test_the_median_of_an_even_count_is_between_the_two_in_the_middle():
    got = first({"A": [100, 100, 100.0], "B": [100, 100, 104.0], "C": [100, 100, 110.0], "D": [100, 100, 120.0]})
    assert got.median == pytest.approx(7)


def test_a_listed_split_and_bonus_are_undone_and_multiply():
    closes = {"ALPHA": [300, 100, 110.0], "STEADY": [100, 100, 100.0]}
    both = [listed("ALPHA", 1, "FV SPLT FRM RS 2 TO RE 1"), listed("ALPHA", 1, "BONUS 1:2")]
    got = first(closes, both)
    assert got.average == pytest.approx(5) and got.unexplained == 0


def test_one_event_listed_twice_is_used_once():
    twice = [listed("ALPHA", 1, "BONUS 1:1"), listed("ALPHA", 1, "BONUS- 1:1")]
    got = first({"ALPHA": [100, 50, 50.0], "STEADY": FLAT[:3]}, twice)
    assert got.stocks == 2 and got.average == pytest.approx(0)


def test_a_ratio_the_price_did_not_follow_is_not_used():
    report = Report()
    got = first({"ALPHA": [100, 101, 102.0], "STEADY": FLAT[:3]}, [listed("ALPHA", 1, "BONUS 1:1")], report=report)
    assert got.stocks == 2 and got.average == pytest.approx(1)
    assert report.not_used == [("ALPHA", "2024-07-02", 2.0)] and report.used == 0


@pytest.mark.parametrize("after, kept", [(70.0, False), (70.1, True), (142.8, True), (142.9, False), (30.0, False)])
def test_an_unexplained_move_leaves_the_share_out_and_is_counted(after, kept):
    got = first({"ALPHA": [100, after, after], "STEADY": FLAT[:3]})
    assert (got.stocks, got.unexplained) == ((2, 0) if kept else (1, 1))


def test_only_the_windows_that_span_the_move_lose_the_share():
    closes = {"ALPHA": [100, 100, 50, 50, 50.0, 50], "STEADY": [100.0] * 6}
    got = {a.bought[-2:]: a.unexplained for a in averages(sessions(closes), (), (), (2,))}
    assert got == {"01": 1, "02": 1, "03": 0, "04": 0}  # bought on the 3rd, after the fall


def test_a_share_under_one_rupee_on_the_buying_day_is_left_out():
    got = first({"PENNY": [0.95, 1.0, 1.05], "RUPEE": [1.0, 1.0, 1.1], "STEADY": FLAT[:3]})
    assert (got.stocks, got.under_one_rupee) == (2, 1) and got.average == pytest.approx(5)


def test_a_share_with_no_price_on_the_last_day_keeps_its_last_one():
    got = first({"GONE": [100, 80, None], "STEADY": FLAT[:3]})
    assert (got.stocks, got.on_last_price) == (2, 1) and got.average == pytest.approx(-10)


def test_a_share_that_did_not_trade_on_the_buying_day_was_not_bought():
    got = first({"LATE": [None, 100, 200.0], "STEADY": FLAT[:3]})
    assert got.stocks == 1


def test_a_share_is_followed_to_its_new_isin_and_only_by_the_list():
    closes = {"ALPHA": [100, 50, 55.0], "STEADY": FLAT[:3]}
    old, new = isin("ALPHA"), isin("ALPHA", 2)
    isins = {"ALPHA": [old, new, new]}
    split = [listed("ALPHA", 1, "FV SPLT FRM RS 2 TO RE 1")]
    got = first(closes, split, [changed(1, old, new)], isins)
    assert got.average == pytest.approx(5) and got.on_last_price == 0
    # Without the change in the list they are two shares, whatever the symbol says.
    assert first(closes, split, (), isins).on_last_price == 1
    # A split nobody listed comes with a new ISIN too, and is still unexplained.
    assert first(closes, (), [changed(1, old, new)], isins).unexplained == 1


def test_a_split_on_a_day_the_share_did_not_trade_counts_at_its_next_price():
    got = first({"ALPHA": [100, None, 50.0], "STEADY": FLAT[:3]}, [listed("ALPHA", 1, "BONUS 1:1")])
    assert got.average == pytest.approx(0) and got.stocks == 2


def test_an_action_is_matched_by_the_symbol_of_its_day():
    """The list has the symbol of the day; the share was renamed just after it."""
    closes = {"OLDNAME": [100, None, None], "NEWNAME": [None, 50, 50.0], "STEADY": FLAT[:3]}
    one = isin("SAME")
    isins = {"OLDNAME": [one] * 3, "NEWNAME": [one] * 3}
    assert first(closes, [listed("OLDNAME", 1, "BONUS 1:1")], (), isins).stocks == 2


def test_what_cannot_be_read_or_found_is_reported():
    report = Report()
    actions = [listed("ALPHA", 1, "FV SPLT FRM RS 10/- TO RS"), listed("NOBODY", 1, "BONUS 1:1"),
               listed("ALPHA", 400, "BONUS 1:1")]  # fmt: skip
    first({"ALPHA": FLAT[:3], "STEADY": FLAT[:3]}, actions, report=report)
    assert report.unreadable == [actions[0]] and report.not_traded == 1 and report.ratios_read == 0


def test_a_window_that_has_not_finished_has_no_average():
    market = sessions({"ALPHA": FLAT, "BETA": FLAT})
    assert [(a.bought[-2:], a.window) for a in averages(market, (), (), (2, 4))] == [
        ("01", 2), ("01", 4), ("02", 2), ("03", 2)]  # fmt: skip


def test_a_day_with_nothing_to_average_has_no_answer():
    assert list(averages(sessions({"PENNY": [0.5] * 4}), (), (), (2,))) == []
    assert [a.stocks for a in averages(sessions({"ONLY": [5.0] * 3}), (), (), (2,))] == [1]
