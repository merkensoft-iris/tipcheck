"""A folder of files into `market.sqlite`: what is taken, what is refused, and what is read back."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from markettest import Folder, isin, sessions, weekdays
from tipcheckmarket import Average, LoadFailed, MarketFile, Missing, load_folder
from tipcheckmarket.__main__ import main

DAYS = weekdays(12)  # five in the older layout, seven in the newer


def market(count=12):
    """ALPHA rises 1 a day and splits 2:1 on the 7th; BETA stands still; CRASH halves on the 3rd."""
    alpha = [100.0 + n if n < 6 else (100.0 + n) / 2 for n in range(count)]
    return sessions({"ALPHA": alpha, "BETA": [50.0] * count, "CRASH": [40.0] * 2 + [20.0] * (count - 2)},
                    {"ALPHA": [isin("ALPHA")] * 6 + [isin("ALPHA", 2)] * (count - 6)})  # fmt: skip


SPLIT = ("ALPHA", "BE EQ", DAYS[6].isoformat(), "FV SPLT FRM RS 2 TO RE 1", "yes")
NEW_ISIN = (DAYS[6].isoformat(), isin("ALPHA"), isin("ALPHA", 2))


@pytest.fixture
def folder(tmp_path):
    made = Folder(tmp_path / "held")
    made.market(market())
    made.lists([SPLIT], [NEW_ISIN])
    return made


def read(tmp_path) -> MarketFile:
    found = MarketFile.read(tmp_path / "data")
    assert isinstance(found, MarketFile), found
    return found


def test_a_folder_is_loaded_across_the_change_of_layout(folder, tmp_path):
    done = load_folder(folder.path, tmp_path / "data")
    assert (done.sessions, done.held, done.first, done.last) == (12, 12, "2024-07-01", "2024-07-16")
    assert done.averages == 11 + 7 + 2  # 1 session from each of the first 11 days, 5 from 7, 10 from 2
    got = read(tmp_path).average("2024-07-03", 5)  # the day CRASH halved: after it, CRASH stands still
    assert isinstance(got, Average) and (got.stocks, got.unexplained) == (3, 0)
    assert got.average == pytest.approx(100 * (107 / 102 - 1) / 3) and got.median == pytest.approx(0)
    assert read(tmp_path).average("2024-07-01", 5).unexplained == 1


def test_the_same_folder_again_changes_nothing(folder, tmp_path):
    load_folder(folder.path, tmp_path / "data")
    before = list(read(tmp_path).conn.iterdump())
    done = load_folder(folder.path, tmp_path / "data")
    assert (done.sessions, done.averages, done.report) == (0, 0, None)
    assert list(read(tmp_path).conn.iterdump()) == before


def test_later_days_top_it_up_as_if_loaded_at_once(folder, tmp_path):
    first = load_folder(folder.path, tmp_path / "data", to=DAYS[7])
    assert first.last == DAYS[7].isoformat() and first.held == 8
    more = load_folder(folder.path, tmp_path / "data")
    assert (more.sessions, more.held) == (4, 12)
    load_folder(folder.path, tmp_path / "once")
    rows = "SELECT * FROM average ORDER BY bought, window"
    assert read(tmp_path).conn.execute(rows).fetchall() == MarketFile.read(
        tmp_path / "once").conn.execute(rows).fetchall()  # fmt: skip


def test_days_the_paced_fetch_kept_top_it_up_without_the_lists(folder, tmp_path):
    load_folder(folder.path, tmp_path / "data")
    kept = Folder(tmp_path / "kept")
    day = weekdays(13)[12]
    rows = [(isin("ALPHA", 2), "ALPHA", 56.0, 55.5), (isin("BETA"), "BETA", 50.0, 50.0)]
    kept.day(day, rows, name=f"{day}.csv")
    assert load_folder(kept.path, tmp_path / "data").last == day.isoformat()
    # A correction that NSE made later is taken instead of the first file, and worked out again.
    rows[1] = (isin("BETA"), "BETA", 55.0, 50.0)
    kept.day(day, rows, name=f"{day}.corrected-20240718T200000.csv")
    done = load_folder(kept.path, tmp_path / "data")
    assert done.sessions == 1 and done.averages > 0
    assert read(tmp_path).average(DAYS[7].isoformat(), 5).average == pytest.approx(
        (100 * (112 / 107 - 1) + 10 + 0) / 3)  # fmt: skip


@pytest.mark.parametrize("gone", [3, 8])
def test_a_missing_session_is_found_and_nothing_is_written(tmp_path, gone):
    made = Folder(tmp_path / "holed")
    moving = {name: [100.0 + step * n for n in range(12)] for name, step in (("A", 1), ("B", 2), ("C", 3))}
    made.market(sessions(moving), leave_out=(gone,))
    made.lists()
    with pytest.raises(LoadFailed, match=f"{DAYS[gone + 1]} does not follow on from {DAYS[gone - 1]}: 0 of 3"):
        load_folder(made.path, tmp_path / "data")
    assert not (tmp_path / "data" / "market.sqlite").exists()


def test_a_day_before_the_ones_held_is_refused(folder, tmp_path):
    late = Folder(tmp_path / "late")
    late.market(market(), leave_out=(0, 1))
    late.lists([SPLIT], [NEW_ISIN])
    load_folder(late.path, tmp_path / "data")
    with pytest.raises(LoadFailed, match="2024-07-01 is before 2024-07-16"):
        load_folder(folder.path, tmp_path / "data")
    assert read(tmp_path).span() == ("2024-07-03", "2024-07-16")


def test_a_broken_file_stops_the_load(folder, tmp_path):
    (folder.path / "2024" / f"BhavCopy_NSE_CM_0_0_0_{DAYS[11]:%Y%m%d}_F_0000.csv.zip").write_bytes(b"not a zip")
    with pytest.raises(LoadFailed, match="20240716.*not a zip file"):
        load_folder(folder.path, tmp_path / "data")
    assert not (tmp_path / "data" / "market.sqlite").exists()


def test_a_row_that_does_not_parse_stops_the_load(folder, tmp_path):
    day = DAYS[11]
    folder.day(day, [(isin("BETA"), "BETA", 50.0, 50.0)], extra=(f"{day},{isin('ALPHA', 2)},ALPHA,EQ,x,1,1,1,1,10",))
    with pytest.raises(LoadFailed, match="1 rows did not parse .*OpnPric is 'x'"):
        load_folder(folder.path, tmp_path / "data")


def test_the_lists_are_needed_and_go_together(tmp_path):
    made = Folder(tmp_path / "held")
    made.market(market())
    with pytest.raises(LoadFailed, match="without them every split"):
        load_folder(made.path, tmp_path / "data")
    made.lists()
    (made.path / "isin-changes-derived.csv").unlink()
    with pytest.raises(LoadFailed, match="used together"):
        load_folder(made.path, tmp_path / "data")


def test_the_day_both_layouts_were_published_counts_once(folder, tmp_path):
    day = DAYS[4]
    rows = [(isin("ALPHA"), "ALPHA", 104.0, 103.0), (isin("BETA"), "BETA", 50.0, 50.0), (isin("CRASH"), "CRASH", 20.0, 20.0)]
    folder.day(date(2024, 7, 8), rows, name="ignored.txt")
    udiff = "TradDt,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol"
    lines = [udiff] + [f"{day},{i},{s},EQ,{c},{c},{c},{c},{p},10" for i, s, c, p in rows]
    (folder.path / f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv").write_text("\n".join(lines) + "\n")
    assert load_folder(folder.path, tmp_path / "data").held == 12


# What is said when there is no average ------------------------------------------


def test_every_missing_average_says_why(folder, tmp_path):
    nothing = MarketFile.read(tmp_path / "data")
    assert nothing == Missing("unavailable", "NSE's daily files for the whole market are not loaded on this computer")
    assert not (tmp_path / "data").exists()  # looking for it does not make it
    load_folder(folder.path, tmp_path / "data")
    held = read(tmp_path)
    assert held.average("2017-12-29", 5).status == "before_price_history"
    assert "no session on 2024-07-06" in held.average("2024-07-06", 5).reason
    assert "end on 2024-07-16, before 5 sessions" in held.average("2024-07-15", 5).reason
    assert "end on 2024-07-16" in held.average("2024-09-02", 5).reason
    assert held.average("2024-07-01", 7).status == "not_computed"


def test_a_file_made_before_a_window_was_added_says_so_until_it_is_loaded_again(folder, tmp_path):
    load_folder(folder.path, tmp_path / "data")
    market = MarketFile.write(tmp_path / "data")
    market.conn.execute("DELETE FROM average WHERE window = 1")
    made_from = market.meta("averages_from").partition(" over ")[2]
    market.set_meta("averages_from", f"average-stock/1 windows 5,10,21,42,63 over {made_from}")
    market.conn.execute("COMMIT")
    market.close()
    older = read(tmp_path)
    why = Missing("unavailable", "market.sqlite was made before the average over 1 session was added; load NSE's daily files again")
    assert older.average("2024-07-01", 1) == older.without(1) == why
    assert older.without(5) is None and isinstance(older.average("2024-07-01", 5), Average)
    older.close()

    again = load_folder(folder.path, tmp_path / "data")  # the same folder, with nothing new in it
    assert (again.sessions, again.averages) == (0, 20)
    now = read(tmp_path)
    assert now.without(1) is None and now.average("2024-07-01", 1).sold == "2024-07-02"
    assert now.average("2024-07-16", 1) == Missing("unavailable", "NSE's daily files held here end on 2024-07-16, before 1 session had passed")


def test_a_reader_cannot_write(folder, tmp_path):
    load_folder(folder.path, tmp_path / "data")
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        read(tmp_path).set_meta("a", "b")


def test_a_file_of_another_version_is_refused_in_words(folder, tmp_path, capsys):
    load_folder(folder.path, tmp_path / "data")
    conn = sqlite3.connect(tmp_path / "data" / "market.sqlite")
    conn.execute("PRAGMA user_version = 9")
    conn.close()
    assert "version 9" in MarketFile.read(tmp_path / "data").reason
    assert main([str(folder.path), "--data", str(tmp_path / "data")]) == 1
    assert "delete it and load NSE's files again" in capsys.readouterr().err


# The command ------------------------------------------------------------------------


def test_the_command_says_what_it_did(folder, tmp_path, capsys):
    folder.lists([SPLIT, ("BETA", "EQ", DAYS[3].isoformat(), "BONUS 1:1", "yes")], [NEW_ISIN], through="2024-07-12")
    assert main([str(folder.path), "--data", str(tmp_path / "data")]) == 0
    said = capsys.readouterr().out
    assert "12 sessions loaded; 12 held, 2024-07-01 to 2024-07-16" in said
    assert "2 listed splits and bonuses read, 1 used; 1 did not fit the price (BETA 2024-07-04)" in said
    assert "1 moves of -30% or +43% are left unexplained" in said
    assert "ends on 2024-07-12" in said


def test_the_command_fails_in_words(tmp_path, capsys):
    assert main([str(tmp_path / "nowhere"), "--data", str(tmp_path / "data")]) == 1
    assert "nothing was written" in capsys.readouterr().err
