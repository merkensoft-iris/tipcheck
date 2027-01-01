"""Which rows become bars, and what is said about the rest."""

from __future__ import annotations

from datetime import date

import pytest

from bhavtest import ALPHA, BETA, GAMMA, HEADER, MON, TUE, bhav, older, older_row, row
from nsebhavcopy import BadFile, parse_csv


def test_main_board_share_series_are_kept_and_the_rest_counted():
    parsed = parse_csv(
        bhav(
            row(MON, ALPHA, "ALPHA", "EQ"),
            row(MON, BETA, "BETA", "BE"),
            row(MON, GAMMA, "GAMMA", "BZ"),
            row(MON, "INE000D01015", "SMALL", "SM"),
            row(MON, "IN0020260011", "GOVBOND", "GS"),
            row(MON, "INE000A20011", "ALPHA-RE", "BE"),
            row(MON, "INE000E01013", "QUIET", "EQ", (0, 0, 0, 0), 0),
        ),
        MON,
    )
    assert set(parsed.bars) == {ALPHA, BETA, GAMMA}
    assert parsed.skipped == {
        "another series": 2, "rights entitlement": 1, "no trade that day": 1
    }  # fmt: skip
    assert parsed.rows == len(parsed.bars) + parsed.skipped.total()
    bar = parsed.bars[ALPHA]
    assert (bar.open, bar.high, bar.low, bar.close, bar.volume) == (100, 110, 95, 105, 1000)


def test_two_rows_for_one_isin_keep_the_same_one_whatever_the_order():
    be_big = row(MON, ALPHA, "ALPHA", "BE", (50, 60, 40, 55), 9000)
    eq_small = row(MON, ALPHA, "ALPHA", "EQ", (100, 110, 95, 105), 10)
    eq_big = row(MON, ALPHA, "ALPHA2", "EQ", (101, 111, 96, 106), 20)
    for rows in ([be_big, eq_small, eq_big], [eq_big, eq_small, be_big]):
        parsed = parse_csv(bhav(*rows), MON)
        assert parsed.bars[ALPHA].close == 106  # EQ before BE, then the larger volume
        assert parsed.skipped == {"second row for the ISIN": 2}


@pytest.mark.parametrize(
    "bad, why",
    [
        (row(MON, BETA, "BETA").replace(",95,", ",abc,"), "LwPric is 'abc'"),
        (row(MON, BETA, "BETA").replace(",95,", ",,"), "LwPric is ''"),
        (row(MON, BETA, "BETA").replace(",95,", ",nan,"), "LwPric is 'nan'"),
        (row(MON, BETA, "BETA", ohlc=(100, 90, 95, 105)), "do not fit together"),
        (row(MON, "", "BETA"), "ISIN ''"),
        (row("", BETA, "BETA"), "no trade date"),
        (f"{MON},{MON},CM", "3 cells under 34 columns"),
    ],
)
def test_a_row_that_does_not_parse_is_counted_and_named(bad, why):
    parsed = parse_csv(bhav(row(MON, ALPHA, "ALPHA"), bad), MON)
    assert set(parsed.bars) == {ALPHA}
    assert parsed.skipped == {"did not parse": 1}
    assert parsed.unreadable[0].startswith("line 3: ") and why in parsed.unreadable[0]


def test_a_file_for_another_date_is_not_data():
    with pytest.raises(BadFile, match="asked for 2026-09-08, but line 2 is dated 2026-09-07"):
        parse_csv(bhav(row(MON, ALPHA, "ALPHA")), TUE)


@pytest.mark.parametrize(
    "data", [b"", b"SYMBOL,SERIES,OPEN\nALPHA,EQ,1\n", bhav(), HEADER.encode()]
)
def test_a_file_that_is_not_the_layout_or_has_no_bars_is_not_data(data):
    with pytest.raises(BadFile):
        parse_csv(data, MON)


def test_columns_are_found_by_name():
    lines = bhav(row(MON, ALPHA, "ALPHA")).decode().splitlines()
    moved = "\n".join(",".join(reversed(line.split(","))) for line in lines).encode()
    assert parse_csv(moved, MON).bars == parse_csv(bhav(row(MON, ALPHA, "ALPHA")), MON).bars


OLD = date(2020, 7, 13)


def test_the_older_layout_gives_the_same_bars():
    rows = [(ALPHA, "ALPHA", "EQ"), (BETA, "BETA", "BE"), ("IN0020260011", "GOVBOND", "GS")]
    then = parse_csv(older(*(older_row(OLD, *r) for r in rows)), OLD)
    now = parse_csv(bhav(*(row(OLD, *r) for r in rows)), OLD)
    assert then == now
    assert set(then.bars) == {ALPHA, BETA} and then.bars[ALPHA].previous_close == 100


def test_the_older_layouts_odd_file_reads_too():
    """One real file has no trailing comma, Windows line ends and dates with two-digit years."""
    lines = older(older_row(OLD, ALPHA, "ALPHA")).decode().replace("13-JUL-2020", "13-Jul-20").splitlines()
    odd = "\r\n".join(line.removesuffix(",") for line in lines).encode()
    assert parse_csv(odd, OLD).bars == parse_csv(older(older_row(OLD, ALPHA, "ALPHA")), OLD).bars


@pytest.mark.parametrize("dated", ["14-JUL-2020", "13-JUX-2020", "13072020"])
def test_an_older_file_for_another_date_is_not_data(dated):
    data = older(older_row(OLD, ALPHA, "ALPHA")).replace(b"13-JUL-2020", dated.encode())
    with pytest.raises(BadFile, match=f"asked for 2020-07-13, but line 2 is dated {dated}"):
        parse_csv(data, OLD)


def test_an_older_file_without_a_column_says_which():
    with pytest.raises(BadFile, match="not the older layout: no column CLOSE"):
        parse_csv(older(older_row(OLD, ALPHA, "ALPHA")).replace(b"CLOSE,LAST", b"SHUT,LAST"), OLD)


@pytest.mark.parametrize("said", ["", "-", "0"])
def test_a_bar_is_kept_without_a_previous_close(said):
    line = older_row(OLD, ALPHA, "ALPHA").replace("105,105,100,1000", f"105,105,{said},1000")
    assert parse_csv(older(line), OLD).bars[ALPHA].previous_close is None
