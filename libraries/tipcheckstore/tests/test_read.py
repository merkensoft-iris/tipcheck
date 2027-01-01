"""The read side: picking a company, the card tallies, and the lineage behind a number."""

from __future__ import annotations

from storetest import AT, add_filing, add_series, add_source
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


# --- what is held ---------------------------------------------------------

KEY = "NSE_EQ|INE000A01027"
LOCATORS = ("raw/upstox/day/NSE_EQ_INE000A01027/", "https://upstox.invalid/NSE_EQ%7CINE000A01027/")


def held(store, **over):
    return read.held(store, 1, **{"instrument_key": KEY, "price_locators": LOCATORS, **over})


def add_bars(store, series_id, *days):
    with store:
        store.executemany(
            "INSERT INTO price_bar (series_id, session_date, close) VALUES (?, ?, 100)",
            [(series_id, day) for day in days])


def test_nothing_held_is_a_count_of_zero_and_no_dates(store):
    found = held(store, benchmarks={"nifty-50": "NSE_INDEX|Nifty 50"})
    nothing = {"count": 0, "first": None, "last": None, "fetched_at": None}
    for kind in ("results", "shareholding", "corporate_actions", "news"):
        assert {**nothing, "companies": 0}.items() <= found[kind].items(), kind
    assert found["prices"] == {**nothing, "instrument_key": KEY, "last_try": None, "others": []}
    assert found["benchmarks"] == {"nifty-50": nothing}
    assert found["companies"] == 1


def test_filings_are_counted_with_the_ones_that_had_no_file(store):
    for period_end, outcome in (("2026-03-31", "content"), ("2026-06-30", "absent"), ("2026-09-30", "content")):
        source_id = add_source(store, "nse_results_xbrl", f"{period_end}.xml", None)
        filing_id = add_filing(store, source_id, period_end)
        with store:
            store.execute("UPDATE source SET outcome = ? WHERE source_id = ?", (outcome, source_id))
            store.execute("UPDATE filing SET xbrl_format = ? WHERE filing_id = ?",
                          ("banking" if outcome == "content" else None, filing_id))
    assert held(store)["results"] == {
        "count": 3, "first": "2026-03-31", "last": "2026-09-30", "fetched_at": AT, "no_file": 1,
        "format": "banking", "companies": 1}


def test_prices_are_the_current_series_and_a_superseded_one_is_not_counted(store):
    old = add_series(store, KEY, "2026-12-01T21:00:00+05:30")
    add_bars(store, old, "2026-11-30", "2026-12-01")
    new = add_series(store, KEY, "2026-12-24T21:00:00+05:30", supersedes=old)
    add_bars(store, new, "2026-12-22", "2026-12-23", "2026-12-24")
    prices = held(store)["prices"]
    assert (prices["count"], prices["first"], prices["last"], prices["fetched_at"]) == (
        3, "2026-12-22", "2026-12-24", "2026-12-24T21:00:00+05:30")
    assert prices["others"] == []


def test_an_earlier_isins_prices_are_told_apart_from_the_current_ones(store):
    with store:
        store.executemany(
            "INSERT INTO company_alias (company_id, kind, value) VALUES (1, 'isin', ?)",
            [("INE000A01019",), ("INE000A01027",)])
    add_bars(store, add_series(store, "NSE_EQ|INE000A01019", AT), "2025-08-11")
    add_bars(store, add_series(store, "NSE_EQ|INE999Z01019", AT), "2025-08-11")
    prices = held(store)["prices"]
    assert prices["count"] == 0
    assert [(o["instrument_key"], o["count"]) for o in prices["others"]] == [("NSE_EQ|INE000A01019", 1)]
    assert [o["count"] for o in held(store, instrument_key=None, price_locators=())["prices"]["others"]] == [1]


def test_the_last_try_is_the_newest_row_for_this_instrument_whatever_its_outcome(store):
    rows = [
        (LOCATORS[0] + "a.json.gz", "2026-12-24T21:00:00+05:30", "content", "read"),
        (LOCATORS[1] + "days/1/x", "2026-12-28T21:00:00+05:30", "content", "kept but not used"),
        (LOCATORS[1] + "days/1/y", "2026-12-28T21:00:00+05:30", "failed", "Upstox did not answer in time"),
        ("raw/upstox/day/NSE_EQ_INE000B01017/a.json.gz", "2026-12-29T21:00:00+05:30", "content", "another company's"),
    ]
    with store:
        store.executemany("INSERT INTO source (kind, locator, fetched_at, outcome, detail)"
                          " VALUES ('upstox_day', ?, ?, ?, ?)", rows)
    assert dict(held(store)["prices"]["last_try"]) == {
        "fetched_at": "2026-12-28T21:00:00+05:30", "outcome": "failed", "detail": "Upstox did not answer in time"}


def test_the_vs_market_card_names_the_releases_it_could_not_count(store, source):
    run = RunSpec(company_id=1, check_id="vs_market", version="1.0.0", origin="app", started_at=AT)
    save_run(store, run, [
        Answer(company_id=1, check_id="vs_market", subject="release/2026-06-30/C", subject_date="2026-06-30",
               inputs=[("source", source)]),
        Answer(company_id=1, check_id="vs_market", subject="release/2026-09-30/C", subject_date="2026-09-30",
               status="too_recent", reason="a month has not passed", inputs=[("source", source)])])
    assert [tuple(gap.values()) for gap in read.card_vs_market(store, 1)["gaps"]] == [
        ("release/2026-09-30/C", "2026-09-30", "too_recent", "a month has not passed")]
