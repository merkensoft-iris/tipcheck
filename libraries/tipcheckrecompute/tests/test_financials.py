from __future__ import annotations

from datetime import date

from recomputetest import row

from tipcheckrecompute.financials import group_by_symbol, held_back_periods, load_financials, two_period_files


def test_load_financials_parses_rupees_dates_and_basis(tmp_path):
    csv_path = tmp_path / "financials.csv"
    csv_path.write_text(
        "symbol,source,period_end,cons,kind,audited,broadcast,xbrl,file,eps,revenue,profit,board,quarter_context\n"
        "360ONE,integrated,30-SEP-2026,Consolidated,Original,Un-Audited,15-Oct-2026 19:05:15,"
        "https://nsearchives.nseindia.in/corporate/xbrl/x,xbrl/360ONE/x.xml,7.37,11438300000,3001100000,"
        "2026-10-15,yes\n"
        "ABB,legacy,30-Jun-2018,Non-Consolidated,Original,Un-Audited,02-Aug-2018 17:34:35,"
        "https://nsearchives.nseindia.in/corporate/xbrl/y,xbrl/ABB/y.xml,4.82,27127300000.00,1021500000.00,,"
        "assumed-OneD\n"
        "AADHARHFC,integrated,30-SEP-2019,Consolidated,Original,Un-Audited,31-Jan-2020 15:36:31,"
        "https://nsearchives.nseindia.in/corporate/xbrl/-,,,,,,\n"
    )
    rows = load_financials(csv_path)
    assert len(rows) == 3

    a = rows[0]
    assert a.symbol == "360ONE"
    assert a.period_end == date(2026, 9, 30)
    assert a.basis == "C"
    assert a.profit == 3001100000.0
    assert a.has_file and a.has_data

    b = rows[1]
    assert b.basis == "S"  # Non-Consolidated -> standalone

    c = rows[2]
    assert not c.has_file
    assert c.profit is None
    assert not c.has_data


def test_two_period_files_groups_by_symbol_and_file():
    dlf_file = "xbrl/DLF/same.xml"
    rows = [
        row("DLF", "2019-06-30", file=dlf_file, profit=41394000.0),
        row("DLF", "2019-03-31", file=dlf_file, profit=41394000.0),
        row("DLF", "2019-09-30", file="xbrl/DLF/other.xml", profit=50000000.0),
    ]
    dups = two_period_files(rows)
    assert set(dups) == {("DLF", dlf_file)}
    assert len(dups[("DLF", dlf_file)]) == 2


def test_held_back_periods_keeps_the_later_period():
    dlf_file = "xbrl/DLF/same.xml"
    rows = [
        row("DLF", "2019-06-30", file=dlf_file, profit=41394000.0),
        row("DLF", "2019-03-31", file=dlf_file, profit=41394000.0),
    ]
    held = held_back_periods(rows)
    assert held == {("DLF", "C", date(2019, 3, 31)): date(2019, 6, 30)}


def test_held_back_periods_ignores_files_with_one_period():
    rows = [row("DLF", "2019-09-30", file="xbrl/DLF/once.xml", profit=1.0)]
    assert held_back_periods(rows) == {}


def test_group_by_symbol():
    rows = [row("AADHARHFC", "2024-03-31", profit=1.0), row("ABB", "2024-03-31", profit=1.0)]
    grouped = group_by_symbol(rows)
    assert set(grouped) == {"AADHARHFC", "ABB"}
    assert len(grouped["AADHARHFC"]) == 1
