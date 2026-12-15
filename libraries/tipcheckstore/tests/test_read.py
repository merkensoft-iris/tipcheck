"""The read side: picking a company, the card tallies, and the lineage behind a number."""

from __future__ import annotations

from storetest import AT, add_source
from tipcheckstore import read
from tipcheckstore.save import Answer, Measure, RunSpec, save_run


def seed_two_windows(store, source):
    run = RunSpec(company_id=1, check_id="vs_market", version="1.0.0", origin="app", started_at=AT)
    answers = []
    for i, (x21, x63, status) in enumerate(
        [(3.0, 4.0, "ok"), (-1.0, 2.0, "ok"), (None, None, "too_recent")]
    ):
        answers.append(Answer(
            company_id=1, check_id="vs_market", subject=f"release/2026-0{i + 3}-31/C",
            subject_date=f"2026-0{i + 3}-31",
            measures=[
                Measure("fwd21_x_nb", value=x21, status=status),
                Measure("fwd63_x_nb", value=x63, status=status),
            ],
            inputs=[("source", source)],
        ))
    save_run(store, run, answers)


def test_an_old_symbol_still_finds_the_company(store):
    with store:
        store.execute(
            "INSERT INTO company_alias (company_id, kind, value, valid_to)"
            " VALUES (1, 'nse_symbol', 'NAZ', '2024-01-01')"
        )
    assert [row["company_id"] for row in read.find_company(store, "NAZ")] == [1]
    assert [row["company_id"] for row in read.find_company(store, "naz")] == [1]


def test_a_company_matching_on_two_aliases_is_listed_once(store):
    with store:
        store.execute(
            "INSERT INTO company_alias (company_id, kind, value) VALUES (1, 'name', 'NAZARA LTD')"
        )
    assert len(read.find_company(store, "NAZARA")) == 1


def test_a_wildcard_in_the_search_is_not_a_wildcard(store):
    assert read.find_company(store, "%") == []


def test_the_vs_market_tally_counts_only_complete_windows(store, source):
    seed_two_windows(store, source)
    card = read.card_vs_market(store, 1)
    assert card["windows"][21].counts["beat"] == 1
    assert card["windows"][21].total == 2
    assert card["windows"][63].counts["beat"] == 2
    stored = [row["status"] for row in read.measure_values(store, 1, "vs_market", "fwd21_x_nb")]
    assert sorted(stored) == ["ok", "ok", "too_recent"], "the sealed-off window is stored, not tallied"


def test_the_tally_says_what_rule_produced_it(store, source):
    seed_two_windows(store, source)
    assert read.card_vs_market(store, 1)["windows"][21].rule


def test_lineage_names_the_file_a_number_came_from(store, source):
    seed_two_windows(store, source)
    result_id = store.execute("SELECT min(result_id) FROM result").fetchone()[0]
    rows = read.lineage(store, result_id)
    assert [(r["kind"], r["locator"]) for r in rows] == [("source", "rows4_15.json")]


def test_a_card_with_no_answers_says_so_rather_than_failing(store):
    card = read.card_valuation(store, 1)
    assert card["latest"] is None and card["of"] == 0
    assert read.latest_run(store, 1, "valuation") is None


def test_the_shareholding_card_keys_on_the_listing_quarter(store):
    """NAZARA's 12 October event filing must not displace the quarter-end one Phase 1 shows."""
    with store:
        for period_end, broadcast, promoter, total, enc in (
            ("2026-09-30", "2026-10-21T17:03:47+05:30", 33.98, 384696024.0, 114699640.0),
            ("2026-10-12", "2026-10-21T17:10:33+05:30", 32.00, 408577735.0, 114699640.0),
        ):
            source_id = add_source(store, "nse_shp_xbrl", f"shp/{period_end}.xml", period_end)
            cur = store.execute(
                "INSERT INTO filing (company_id, kind, period_end, broadcast_at, source_id)"
                " VALUES (1, 'shareholding', ?, ?, ?)",
                (period_end, broadcast, source_id),
            )
            store.execute(
                "INSERT INTO shareholding (filing_id, as_of, total_shares, promoter_shares,"
                " promoter_pct, enc_status, enc_shares) VALUES (?,?,?,?,?,'number',?)",
                (cur.lastrowid, "2026-09-30", total, total * promoter / 100, promoter, enc),
            )
    card = read.card_shareholding(store, 1)
    assert card["latest"]["period_end"] == "2026-09-30"
    assert round(card["latest"]["promoter_pct"], 2) == 33.98
    assert round(card["pledged_pct_of_promoter"], 1) == 87.7
    assert round(card["pledged_pct_of_all"], 1) == 29.8
