"""The acceptance test: the committed seed pack, loaded into a fresh store, read back.

The figures below are the design report's own, taken from its section 5 "Done when" list and from
the Phase 1 board the captain accepted. They are the point of this slice: the seed is right when
the screens' numbers come back out of the store unchanged.

One figure does not reproduce and is asserted here at what the data actually gives, with the gap
named rather than hidden: the report counts **1,012** companies and this pack holds **1,004**. The
eight missing ones appear only in the dividend and corporate-action event lists (`div_events.csv`
and NSE's own action list), which the report's own section 1.2 records as *not* recovered — only
their row counts survived. Everything that depends on the recovered files reproduces exactly,
including the three identifier counts that would move if the company grouping itself were wrong:
1,100 ISIN aliases, 84 companies carrying two, and 59 symbol aliases beyond one per company.
"""

from __future__ import annotations

import pytest

from storetest import SEED_DIR
from tipcheckstore import connect, quarter, read
from tipcheckstore.loadseed import load_seed

pytestmark = pytest.mark.skipif(
    not SEED_DIR.exists(), reason=f"the committed seed pack is not at {SEED_DIR}"
)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    conn = connect(tmp_path_factory.mktemp("seed") / "tipcheck.sqlite")
    outcome = load_seed(conn, SEED_DIR)
    return conn, outcome


def count(conn, sql, *args) -> int:
    return conn.execute(sql, args).fetchone()[0]


def company(conn, symbol: str) -> int:
    rows = read.find_company(conn, symbol)
    assert rows, f"{symbol} is not in the seed"
    return rows[0]["company_id"]


def value(measures, name, places=2):
    assert name in measures, f"{name} was not stored"
    raw = measures[name]["value"]
    return measures[name]["status"] if raw is None else round(raw, places)


# --- the counts -----------------------------------------------------------


def test_the_seed_loads_whole(seeded):
    _, outcome = seeded
    assert outcome.seed_version == SEED_DIR.name
    assert outcome.overwritten == 0 and outcome.kept == 0 and outcome.skipped == 0


def test_filings(seeded):
    conn, _ = seeded
    assert count(conn, "SELECT count(*) FROM filing WHERE kind = 'results'") == 14_129
    assert count(conn, "SELECT count(*) FROM filing WHERE kind = 'shareholding'") == 15_318


def test_answers(seeded):
    conn, _ = seeded
    assert count(conn, "SELECT count(*) FROM result") == 30_364
    by_check = dict(conn.execute("SELECT check_id, count(*) FROM result GROUP BY 1"))
    assert by_check == {
        "balance_sheet": 3_665, "breakout_gates": 125, "breakouts": 11_657,
        "price_reaction": 3_943, "results_quality": 3_665, "risks_news": 13,
        "valuation": 3_665, "vs_market": 3_631,
    }


def test_reaction_labels(seeded):
    conn, _ = seeded
    labels = dict(conn.execute(
        "SELECT ifnull(code, 'n/a'), count(*) FROM result"
        " WHERE check_id = 'price_reaction' AND status = 'ok' GROUP BY 1"
    ))
    assert labels == {"followed": 1_147, "ignored": 1_226, "opposed": 782, "n/a": 510}


def test_no_duplicate_results_key(seeded):
    conn, _ = seeded
    assert count(
        conn,
        "SELECT count(*) FROM (SELECT 1 FROM filing WHERE kind = 'results'"
        " GROUP BY company_id, period_end, basis HAVING count(*) > 1)",
    ) == 0
    assert count(
        conn,
        "SELECT count(*) FROM (SELECT 1 FROM result GROUP BY company_id, check_id, subject"
        " HAVING count(*) > 1)",
    ) == 0


def test_companies_and_the_eight_the_recovered_files_cannot_supply(seeded):
    """See this module's own docstring: the report's figure is 1,012, the recovered data gives 1,004."""
    conn, _ = seeded
    assert count(conn, "SELECT count(*) FROM company") == 1_004
    assert count(conn, "SELECT count(*) FROM company_alias WHERE kind = 'isin'") == 1_100
    assert count(
        conn,
        "SELECT count(*) FROM (SELECT 1 FROM company_alias WHERE kind = 'isin'"
        " GROUP BY company_id HAVING count(*) = 2)",
    ) == 84
    extra = count(conn, "SELECT count(*) FROM company_alias WHERE kind = 'nse_symbol'") - count(
        conn, "SELECT count(*) FROM company"
    )
    assert extra == 59


def test_the_import_corrections(seeded):
    conn, _ = seeded
    assert dict(conn.execute("SELECT action, count(*) FROM import_correction GROUP BY 1")) == {
        "checked_unchanged": 7 + 35 * 3, "corrected": 31, "held_back": 12_114 + 37 * 3,
    }


# --- how long a period each filing covers ---------------------------------


def filing(conn, symbol: str, period_end: str, basis: str = "C"):
    """The filing's length, and its facts by context: {context: {concept: (value, status)}}."""
    row = conn.execute(
        "SELECT filing_id, period_months FROM filing"
        " WHERE company_id = ? AND kind = 'results' AND period_end = ? AND basis = ?",
        (company(conn, symbol), period_end, basis),
    ).fetchone()
    facts: dict = {}
    for fact in conn.execute("SELECT * FROM filing_fact WHERE filing_id = ?", (row["filing_id"],)):
        facts.setdefault(fact["context"], {})[fact["concept"]] = (fact["value"], fact["status"])
    return row["period_months"], facts


def test_the_filing_lengths(seeded):
    conn, _ = seeded
    assert dict(conn.execute(
        "SELECT ifnull(period_months, 0), count(*) FROM filing WHERE kind = 'results' GROUP BY 1"
    )) == {0: 506 + 3, 3: 13_623 - 43, 6: 40}


def test_honasa_july_september_2025_is_a_half_year(seeded):
    conn, _ = seeded
    months, facts = filing(conn, "HONASA", "2025-09-30")
    assert months == 6
    assert facts["ytd"]["revenue"] == (11_333_170_000.0, "ok")
    assert facts["ytd"]["profit"] == (805_520_000.0, "ok")
    assert facts["quarter"] == {name: (None, "not_in_filing") for name in ("eps", "profit", "revenue")}
    answers = {
        check: next(
            a for a in read.answers(conn, company(conn, "HONASA"), check)
            if a["result"]["subject"] == "release/2025-09-30/C"
        )
        for check in ("results_quality", "price_reaction")
    }
    recorded = {
        c["name"]: c for c in read.corrections(conn, answers["results_quality"]["result"]["result_id"])
    }
    assert recorded["profit"]["as_imported"] == 805_520_000.0
    assert recorded["profit"]["rule"] == "period_length_from_filing/1"
    assert "six months" in recorded["profit"]["why"]
    assert answers["price_reaction"]["result"]["reason"] == (
        "the filing has no figure for the quarter alone, so the study did not judge the release"
    )


def test_a_quarter_whose_filing_carries_half_year_dates_stays_a_quarter(seeded):
    conn, _ = seeded
    months, facts = filing(conn, "AETHER", "2026-03-31")
    assert months == 3
    assert facts == {"quarter": {
        "eps": (4.07, "ok"), "profit": (540_070_000.0, "ok"), "revenue": (3_051_220_000.0, "ok"),
    }}


def test_a_filing_whose_period_nothing_settles_is_held_back(seeded):
    conn, _ = seeded
    months, facts = filing(conn, "PATELENG", "2019-03-31")
    assert months is None
    assert facts == {"quarter": {name: (None, "held_back") for name in ("eps", "profit", "revenue")}}
    detail = conn.execute(
        "SELECT detail FROM source WHERE locator = '(period length settled) PATELENG 2019-03-31 C'"
    ).fetchone()["detail"]
    assert "revenue 23622000000.0" in detail


@pytest.mark.parametrize("symbol, subject, revenue, profit, label", [
    ("HONASA", "release/2025-09-30/C", 5_380_630_000.0, 392_270_000.0,
     "half-year less June; worked out, not reported"),
    ("SCHAEFFLER", "release/2026-06-30/C", 27_605_500_000.0, 3_257_800_000.0,
     "half-year less March; worked out, not reported"),
])
def test_the_switch_works_the_quarter_out(seeded, monkeypatch, symbol, subject, revenue, profit, label):
    conn, _ = seeded
    cid = company(conn, symbol)
    figures = _card_measures(conn, cid, subject)
    assert (figures["revenue"]["value"], figures["profit"]["value"]) == (revenue, profit)
    assert figures["revenue"]["text"] == figures["profit"]["text"] == label
    assert (figures["eps"]["value"], figures["eps"]["status"]) == (None, "not_in_filing")
    monkeypatch.setattr(quarter, "SHOW_DERIVED_QUARTER", False)
    off = _card_measures(conn, cid, subject)
    assert {off[name]["status"] for name in ("revenue", "profit", "eps")} == {"not_in_filing"}


def _card_measures(conn, company_id, subject):
    releases = read.card_results_quality(conn, company_id)["releases"]
    return next(a["measures"] for a in releases if a["result"]["subject"] == subject)


@pytest.mark.parametrize("symbol", ["MOIL", "JSLL"])
def test_a_half_year_with_no_quarter_before_it_on_the_same_basis_is_not_worked_out(
    seeded, symbol
):
    conn, _ = seeded
    (figures,) = quarter.quarter_figures(conn, company(conn, symbol)).values()
    assert {m["status"] for m in figures.values()} == {"not_in_filing"}


@pytest.mark.parametrize("symbol, subject", [
    ("PATELENG", "release/2019-03-31/C"),
    ("SUNDARMFIN", "release/2018-03-31/S"),
    ("TATAINVEST", "release/2018-03-31/S"),
])
def test_a_held_back_filing_reads_not_in_the_filing_with_its_own_reason(seeded, symbol, subject):
    conn, _ = seeded
    figures = quarter.quarter_figures(conn, company(conn, symbol))[subject]
    assert set(figures) == {"revenue", "profit", "eps"}
    assert {(m["value"], m["status"], m["reason"]) for m in figures.values()} == {
        (None, "not_in_filing", "the period this filing's figures cover is not settled")
    }


def test_a_rename_and_a_reissued_isin_both_still_find_the_company(seeded):
    conn, _ = seeded
    assert company(conn, "PVR") == company(conn, "PVRINOX")
    assert company(conn, "INE418L01021") == company(conn, "INE418L01047") == company(conn, "NAZARA")


# --- the Phase 1 figures --------------------------------------------------


def test_nazara_reads_the_eight_releases_the_board_shows(seeded):
    conn, _ = seeded
    tally = read.card_price_reaction(conn, company(conn, "NAZARA"))["tally"]
    assert tally.counts == {"followed": 1, "ignored": 5, "opposed": 2}
    assert tally.total == 8


def test_nazara_against_the_nifty(seeded):
    conn, _ = seeded
    windows = read.card_vs_market(conn, company(conn, "NAZARA"))["windows"]
    assert (windows[21].counts["beat"], windows[21].total) == (3, 6)
    assert (windows[63].counts["beat"], windows[63].total) == (4, 6)


def test_nazara_latest_valuation_and_balance_sheet(seeded):
    conn, _ = seeded
    cid = company(conn, "NAZARA")
    valuation = read.card_valuation(conn, cid)
    assert valuation["latest"]["result"]["subject"] == "release/2026-09-30/C"
    measures = valuation["latest"]["measures"]
    assert value(measures, "pe", 1) == 1175.6
    assert value(measures, "pb") == 4.04
    assert value(measures, "ev_ebitda", 1) == 53.9
    assert value(measures, "pe_vs_own_median", 1) == 10.8
    balance = read.card_balance_sheet(conn, cid)["latest"]["measures"]
    assert value(balance, "de") == 0.02
    assert value(balance, "fcf", 0) == -341_000_000
    assert value(balance, "receivables_gap", 1) == 35.6
    assert value(balance, "goodwill_share", 1) == 42.8


def test_nazara_shareholding(seeded):
    conn, _ = seeded
    card = read.card_shareholding(conn, company(conn, "NAZARA"))
    assert card["latest"]["period_end"] == "2026-09-30"
    assert round(card["latest"]["promoter_pct"], 2) == 33.98
    assert round(card["pledged_pct_of_promoter"], 1) == 87.7
    assert round(card["pledged_pct_of_all"], 1) == 29.8


def test_nazara_breakouts(seeded):
    conn, _ = seeded
    card = read.card_breakouts(conn, company(conn, "NAZARA"))
    in_2026 = [b for b in card["breakouts"] if b["result"]["subject_date"].startswith("2026")]
    assert (len(in_2026), sum(1 for b in in_2026 if b["result"]["code"] == "held")) == (6, 1)
    assert (card["count"], card["held"]) == (16, 6)


def test_nazara_july_september_2025_is_corrected_at_import(seeded):
    """The defect this whole correction rule exists for: 29.0 as imported, 134.4 as it stands."""
    conn, _ = seeded
    cid = company(conn, "NAZARA")
    row = conn.execute(
        "SELECT * FROM result WHERE company_id = ? AND check_id = 'valuation'"
        "   AND subject = 'release/2025-09-30/C'",
        (cid,),
    ).fetchone()
    measures = {
        m["name"]: m
        for m in conn.execute("SELECT * FROM measure WHERE result_id = ?", (row["result_id"],))
    }
    assert value(measures, "pe", 1) == 134.4
    assert value(measures, "shares", 0) == 370_465_024
    assert measures["ev_ebitda"]["status"] == "held_back"
    assert measures["pe_vs_own_median"]["status"] == "held_back"

    corrections = {c["name"]: c for c in read.corrections(conn, row["result_id"])}
    assert corrections["pe"]["action"] == "corrected"
    assert round(corrections["pe"]["as_imported"], 1) == 29.0
    assert round(corrections["pe"]["corrected"], 1) == 134.4
    assert corrections["pe"]["rule"] == "share_count_from_shp/1"
    assert "370,465,024" in corrections["pe"]["why"]
    assert corrections["ev_ebitda"]["action"] == "held_back"


def test_kotakbank_is_corrected_and_its_split_quarter_is_left_alone(seeded):
    conn, _ = seeded
    cid = company(conn, "KOTAKBANK")
    corrections = {
        (c["subject"], c["name"]): c
        for c in conn.execute(
            "SELECT r.subject, c.* FROM import_correction c JOIN result r USING (result_id)"
            " WHERE r.company_id = ? AND r.check_id = 'valuation'",
            (cid,),
        )
    }
    march = corrections[("release/2026-03-31/C", "pe")]
    assert (round(march["as_imported"], 1), round(march["corrected"], 1)) == (11.9, 19.9)
    december = corrections[("release/2025-12-31/C", "shares")]
    assert december["action"] == "checked_unchanged"


def test_pvrinox_reads_count_the_release_that_is_not_judged(seeded):
    conn, _ = seeded
    tally = read.card_price_reaction(conn, company(conn, "PVRINOX"))["tally"]
    assert tally.counts == {"followed": 4, "ignored": 2, "opposed": 1, "not judged": 1}
    assert tally.total == 8


def test_pvrinox_valuation_balance_sheet_and_shareholding(seeded):
    conn, _ = seeded
    cid = company(conn, "PVRINOX")
    valuation = read.card_valuation(conn, cid)
    measures = valuation["latest"]["measures"]
    assert value(measures, "pe", 1) == 23.4
    assert value(measures, "pb") == 1.9
    assert value(measures, "ev_ebitda", 1) == 5.9
    assert value(measures, "pe_vs_own_median") == 0.47
    assert valuation["with_a_pe"] == 5
    balance = read.card_balance_sheet(conn, cid)["latest"]["measures"]
    assert value(balance, "de") == 0.07
    assert value(balance, "ocf_vs_pat", 1) == 434.6
    assert value(balance, "goodwill_share", 1) == 37.7
    card = read.card_shareholding(conn, cid)
    assert round(card["latest"]["promoter_pct"], 2) == 27.02
    assert round(card["previous"]["promoter_pct"], 2) == 27.53
    assert round(card["pledged_pct_of_promoter"], 1) == 11.1
    assert round(card["pledged_pct_of_all"], 1) == 3.0


def test_pvrinox_against_the_nifty_and_its_breakouts(seeded):
    conn, _ = seeded
    cid = company(conn, "PVRINOX")
    windows = read.card_vs_market(conn, cid)["windows"]
    assert (windows[21].counts["beat"], windows[21].total) == (2, 5)
    assert (windows[63].counts["beat"], windows[63].total) == (3, 5)
    card = read.card_breakouts(conn, cid)
    in_2026 = [b for b in card["breakouts"] if b["result"]["subject_date"].startswith("2026")]
    assert (len(in_2026), sum(1 for b in in_2026 if b["result"]["code"] == "held")) == (1, 1)
    assert (card["count"], card["held"]) == (26, 6)


def test_pvrinox_latest_quarter_reads_as_the_board_shows_it(seeded):
    conn, _ = seeded
    measures = read.card_results_quality(conn, company(conn, "PVRINOX"))["latest"]["measures"]
    assert value(measures, "profit", 0) == 2_631_000_000
    assert value(measures, "profit_base", 0) == 1_055_000_000
    assert value(measures, "revenue_yoy", 1) == 15.5
    assert value(measures, "margin", 1) == 36.5
    assert value(measures, "margin_change", 1) == 3.0
    assert value(measures, "signs_against", 0) == 0


# --- what the store says about what it could not do ----------------------


def test_a_release_before_the_price_history_says_so_rather_than_reading_zero(seeded):
    conn, _ = seeded
    row = conn.execute(
        "SELECT * FROM result WHERE check_id = 'price_reaction'"
        "   AND status = 'before_price_history' LIMIT 1"
    ).fetchone()
    assert row["code"] is None and "1 February 2025" in row["reason"]
    assert count(
        conn, "SELECT count(*) FROM result WHERE status = 'before_price_history'"
    ) == 277


def test_the_550s_valuations_are_held_back_with_the_reason(seeded):
    conn, _ = seeded
    row = conn.execute(
        "SELECT * FROM measure WHERE name = 'pe' AND status = 'held_back' LIMIT 1"
    ).fetchone()
    assert row["value"] is None and "not the close it was struck on" in row["reason"]


def test_the_twelve_two_period_files_are_refused_with_the_reason_not_dropped(seeded):
    conn, _ = seeded
    rows = conn.execute(
        "SELECT * FROM source WHERE outcome = 'refused' AND locator LIKE '(file listed%' ORDER BY locator"
    ).fetchall()
    assert len(rows) == 12
    assert all("listed against" in row["detail"] for row in rows)


def test_a_release_with_no_xbrl_file_is_still_a_filing(seeded):
    conn, _ = seeded
    assert count(
        conn, "SELECT count(*) FROM source WHERE kind = 'nse_results_xbrl' AND outcome = 'absent'"
    ) == 407


def test_every_answer_says_which_run_wrote_it_and_what_it_read(seeded):
    conn, _ = seeded
    assert count(conn, "SELECT count(*) FROM result WHERE run_id IS NULL") == 0
    assert count(
        conn,
        "SELECT count(*) FROM result r WHERE NOT EXISTS"
        " (SELECT 1 FROM result_input i WHERE i.result_id = r.result_id)",
    ) == 0
    assert count(conn, "SELECT count(*) FROM check_run WHERE origin <> 'study_import'") == 0


def test_the_evidence_pack_is_dated_and_points_at_its_study(seeded):
    conn, _ = seeded
    assert count(conn, "SELECT count(*) FROM evidence WHERE pack_version = 'dec-2026'") > 0
    assert count(conn, "SELECT count(*) FROM evidence WHERE source_ref = '' OR study_id = ''") == 0
