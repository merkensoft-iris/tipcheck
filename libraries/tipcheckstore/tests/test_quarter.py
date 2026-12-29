"""The quarter a filing does not report alone: said to be missing, or worked out, by one switch."""

from __future__ import annotations

import pytest

from storetest import AT, add_source
from tipcheckstore import connect, quarter, read
from tipcheckstore.save import Answer, Measure, RunSpec, save_run


@pytest.fixture
def conn(tmp_path):
    conn = connect(tmp_path / "t.sqlite")
    with conn:
        conn.execute("INSERT INTO company VALUES (1, 'TEST', NULL, NULL, ?)", (AT,))
    return conn


def add(conn, period_end, months, figures, basis="C", *, context=None, status="ok"):
    """A results filing with its figures; a longer one also says its quarter is not there."""
    source = add_source(conn, "nse_results_xbrl", f"{period_end} {basis}", None)
    with conn:
        filing = conn.execute(
            "INSERT INTO filing (company_id, kind, period_end, period_months, basis, source_id)"
            " VALUES (1, 'results', ?, ?, ?, ?)", (period_end, months, basis, source),
        ).lastrowid
        for name, value in figures.items():
            facts = [(context or ("quarter" if months == 3 else "ytd"), value, status)]
            if months not in (3, None):
                facts.append(("quarter", None, "not_in_filing"))
            conn.executemany(
                "INSERT INTO filing_fact VALUES (?, ?, ?, ?, 'INR', ?)",
                [(filing, name, *fact) for fact in facts],
            )


HALF = {"revenue": 220.0, "profit": 30.0, "eps": 3.0}
JUNE = {"revenue": 100.0, "profit": 18.0, "eps": 1.8}
SEPTEMBER = "release/2025-09-30/C"


def test_the_switch_is_on():
    assert quarter.SHOW_DERIVED_QUARTER is True


@pytest.mark.parametrize("on", [False, True])
def test_a_quarter_the_filing_does_report_is_left_alone(conn, monkeypatch, on):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", on)
    add(conn, "2025-06-30", 3, JUNE)
    assert quarter.quarter_figures(conn, 1) == {}


def test_off_every_figure_says_it_is_not_in_the_filing_and_what_is(conn, monkeypatch):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", False)
    add(conn, "2025-06-30", 3, JUNE)
    add(conn, "2025-09-30", 6, HALF)
    figures = quarter.quarter_figures(conn, 1)[SEPTEMBER]
    assert {(m["value"], m["status"], m["reason"]) for m in figures.values()} == {
        (None, "not_in_filing", "this filing gives only half-year figures")
    }


def test_on_revenue_and_profit_are_the_half_year_less_the_quarter_before(conn, monkeypatch):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", True)
    add(conn, "2025-06-30", 3, JUNE)
    add(conn, "2025-09-30", 6, HALF)
    figures = quarter.quarter_figures(conn, 1)[SEPTEMBER]
    assert {n: (m["value"], m["text"], m["status"]) for n, m in figures.items()} == {
        "revenue": (120.0, "half-year less June; worked out, not reported", "ok"),
        "profit": (12.0, "half-year less June; worked out, not reported", "ok"),
        "eps": (None, None, "not_in_filing"),
    }
    assert {m["reason"] for m in figures.values()} == {"this filing gives only half-year figures"}


def test_the_quarter_before_can_be_in_the_year_before(conn, monkeypatch):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", True)
    add(conn, "2024-12-31", 3, JUNE)
    add(conn, "2025-03-31", 6, HALF)
    figures = quarter.quarter_figures(conn, 1)["release/2025-03-31/C"]
    assert figures["profit"]["text"] == "half-year less December; worked out, not reported"


@pytest.mark.parametrize("months, before", [
    (6, None),                                             # nothing on file for the quarter before
    (6, dict(months=3, figures=JUNE, basis="S")),          # only on the other basis
    (6, dict(months=6, figures=JUNE)),                     # itself longer than a quarter
    (6, dict(months=3, figures=JUNE, status="held_back")), # itself not to be relied on
    (12, dict(months=3, figures=JUNE)),                    # a full year needs three quarters
])
def test_what_cannot_be_worked_out_is_not_in_the_filing(conn, monkeypatch, months, before):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", True)
    if before:
        add(conn, "2025-06-30", **before)
    add(conn, "2025-09-30", months, HALF)
    figures = quarter.quarter_figures(conn, 1)[SEPTEMBER]
    assert {(m["status"], m["reason"]) for m in figures.values()} == {
        ("not_in_filing", f"this filing gives only {'half' if months == 6 else 'full'}-year figures")
    }


@pytest.mark.parametrize("on", [False, True])
def test_a_filing_whose_period_is_not_settled_never_shows_a_figure(conn, monkeypatch, on):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", on)
    add(conn, "2025-06-30", 3, JUNE)
    add(conn, "2025-09-30", None, dict.fromkeys(HALF), context="quarter", status="held_back")
    figures = quarter.quarter_figures(conn, 1)[SEPTEMBER]
    assert set(figures) == set(HALF)
    assert {(m["value"], m["text"], m["status"], m["reason"]) for m in figures.values()} == {
        (None, None, "not_in_filing", "the period this filing's figures cover is not settled")
    }


@pytest.mark.parametrize("on", [False, True])
def test_the_card_shows_it_and_nothing_is_stored(conn, monkeypatch, on):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", on)
    add(conn, "2025-06-30", 3, JUNE)
    add(conn, "2025-09-30", 6, HALF)
    _answer(conn, [])
    before = conn.total_changes
    profit = read.card_results_quality(conn, 1)["latest"]["measures"]["profit"]
    assert (profit["value"], profit["status"]) == ((12.0, "ok") if on else (None, "not_in_filing"))
    assert conn.total_changes == before
    assert conn.execute("SELECT count(*) FROM measure").fetchone()[0] == 0


def test_a_profit_the_answer_holds_stands_over_the_worked_out_one(conn, monkeypatch):
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", True)
    add(conn, "2025-06-30", 3, JUNE)
    add(conn, "2025-09-30", 6, HALF)
    _answer(conn, [Measure("profit", 11.0)])
    assert read.card_results_quality(conn, 1)["latest"]["measures"]["profit"]["value"] == 11.0


def _answer(conn, measures):
    with conn:
        conn.execute("INSERT INTO check_def (check_id, version, title) VALUES ('results_quality', 'v', 't')")
        conn.execute("INSERT INTO measure_def VALUES ('profit', 'Profit', 'INR', 'results_quality', NULL)")
    save_run(
        conn,
        RunSpec(company_id=1, check_id="results_quality", version="v", origin="app", started_at=AT),
        [Answer(company_id=1, check_id="results_quality", subject=SEPTEMBER,
                subject_date="2025-09-30", computed_at=AT, measures=measures)],
    )
