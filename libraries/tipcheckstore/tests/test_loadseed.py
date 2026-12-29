"""Loading a pack: everything goes through the save routine, so the second load writes nothing."""

from __future__ import annotations

import sqlite3

import pytest

from storetest import add_source
from tipcheckstore import connect, pack as packmod
from tipcheckstore.loadseed import load_newer_seed, load_seed
from tipcheckstore.save import Answer, Measure, RunSpec, save_run

AT = "2026-12-14T00:00:00+05:30"


def tiny_pack() -> packmod.SeedPack:
    seed = packmod.SeedPack(version="tiny-v1")
    seed.add("company", {"company_key": "NAZARA", "display_name": "NAZARA", "sector": "Media",
                         "industry": "Entertainment", "created_at": AT})
    seed.add("company_alias", {"company_key": "NAZARA", "kind": "nse_symbol", "value": "NAZARA",
                               "valid_from": "2021-03-25", "valid_to": None, "source_key": None})
    seed.add("company_alias", {"company_key": "NAZARA", "kind": "isin",
                               "value": "INE418L01047", "valid_from": "2025-11-12",
                               "valid_to": None, "source_key": None})
    seed.add("source", {"source_key": "1", "kind": "study_file", "locator": "rows4_15.json",
                        "sha256": "abc", "published_at": None, "fetched_at": AT,
                        "outcome": "content", "detail": None})
    seed.add("check_def", {"check_id": "valuation", "version": "study:v4", "title": "Valuation",
                           "card_order": 6, "params": "{}", "code_sha": None})
    seed.add("measure_def", {"name": "pe", "label": "Trailing P/E", "unit": "x",
                             "check_id": "valuation", "description": None})
    seed.add("seed_run", {"run_key": "1", "company_key": "NAZARA", "check_id": "valuation",
                          "version": "study:v4", "origin": "study_import", "study_id": "v4",
                          "status": "done", "reason": None, "data_as_of": "2025-09-30",
                          "started_at": AT, "finished_at": AT, "params": "{}"})
    seed.add("result", {"result_key": "1", "run_key": "1", "company_key": "NAZARA",
                        "check_id": "valuation", "subject": "release/2025-09-30/C",
                        "subject_date": "2025-09-30", "code": None, "text": None, "status": "ok",
                        "reason": None, "computed_at": AT})
    seed.add("measure", {"result_key": "1", "name": "pe", "value": 134.44760389752298,
                         "text": None, "status": "ok", "reason": None})
    seed.add("result_input", {"result_key": "1", "kind": "source", "ref_key": "1"})
    seed.add("import_correction", {"result_key": "1", "name": "pe", "action": "corrected",
                                   "as_imported": 28.99545883463081,
                                   "corrected": 134.44760389752298,
                                   "rule": "share_count_from_shp/1", "why": "EPS-implied count",
                                   "evidence": None, "source_ref": "rows4_15.json NAZARA 2509 C"})
    return seed


def test_a_pack_loads_and_the_second_load_writes_nothing(tmp_path):
    out = packmod.write_pack(tiny_pack(), tmp_path / "seed")
    conn = connect(tmp_path / "t.sqlite")

    first = load_seed(conn, out)
    assert (first.companies, first.added, first.runs) == (1, 1, 1)
    assert conn.execute("SELECT count(*) FROM check_run").fetchone()[0] == 1

    second = load_seed(conn, out)
    assert (second.added, second.overwritten, second.kept, second.runs) == (0, 0, 0, 0)
    assert second.skipped == 1
    assert conn.execute("SELECT count(*) FROM check_run").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM result").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM source").fetchone()[0] == 1


def test_the_load_records_which_seed_the_store_was_built_from(tmp_path):
    out = packmod.write_pack(tiny_pack(), tmp_path / "seed")
    conn = connect(tmp_path / "t.sqlite")
    load_seed(conn, out)
    assert conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'seed_version'"
    ).fetchone()[0] == "tiny-v1"


def test_the_correction_keeps_the_study_value_beside_the_corrected_one(tmp_path):
    out = packmod.write_pack(tiny_pack(), tmp_path / "seed")
    conn = connect(tmp_path / "t.sqlite")
    load_seed(conn, out)
    row = conn.execute("SELECT * FROM import_correction").fetchone()
    assert round(row["as_imported"], 1) == 29.0
    assert round(row["corrected"], 1) == 134.4
    assert row["rule"] == "share_count_from_shp/1"
    assert round(conn.execute("SELECT value FROM measure WHERE name='pe'").fetchone()[0], 1) == 134.4


def test_a_pack_that_does_not_match_its_sums_is_refused(tmp_path):
    out = packmod.write_pack(tiny_pack(), tmp_path / "seed")
    (out / "result.csv").write_text("result_key\nbroken\n", encoding="utf-8")
    with pytest.raises(packmod.PackError):
        load_seed(connect(tmp_path / "t.sqlite"), out)


def _pack_with_a_filing(version, *, months, facts, corrected):
    """`tiny_pack` with one results filing, as it was first imported or as a newer pack settles it."""
    seed = tiny_pack()
    seed.version = version
    seed.add("source", {"source_key": "2", "kind": "nse_results_xbrl", "locator": "raw/x.xml",
                        "sha256": None, "published_at": None, "fetched_at": AT,
                        "outcome": "content", "detail": None})
    seed.add("filing", {"filing_key": "1", "company_key": "NAZARA", "kind": "results",
                        "period_end": "2025-09-30", "period_months": months, "basis": "C",
                        "xbrl_format": "indas", "revision": "original", "broadcast_at": None,
                        "board_date": None, "source_key": "2"})
    for context, value, status in facts:
        seed.add("filing_fact", {"filing_key": "1", "concept": "profit", "context": context,
                                 "value": value, "unit": "INR", "status": status})
    if corrected:
        seed.add("source", {"source_key": "3", "kind": "study_file", "locator": "periods.csv",
                            "sha256": "def", "published_at": None, "fetched_at": AT,
                            "outcome": "content", "detail": None})
        seed.add("result_input", {"result_key": "1", "kind": "source", "ref_key": "3"})
        seed.add("import_correction", {"result_key": "1", "name": "pe", "action": "held_back",
                                       "as_imported": 80.0, "corrected": None,
                                       "rule": "period_length_from_filing/1", "why": "six months",
                                       "evidence": None, "source_ref": "financials.csv"})
    return seed


def _everything(conn):
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {t: sorted(map(repr, map(tuple, conn.execute(f"SELECT * FROM {t}")))) for t in tables}


def test_a_newer_seed_settles_a_filings_length_and_keeps_the_prices_pulled_since(tmp_path):
    first = packmod.write_pack(
        _pack_with_a_filing("tiny-v1", months=3, facts=[("quarter", 80.0, "ok")], corrected=False),
        tmp_path / "v1",
    )
    newer = packmod.write_pack(
        _pack_with_a_filing(
            "tiny-v2", months=6, corrected=True,
            facts=[("ytd", 80.0, "ok"), ("quarter", None, "not_in_filing")],
        ),
        tmp_path / "v2",
    )
    conn = connect(tmp_path / "t.sqlite")
    load_seed(conn, first)
    with conn:
        conn.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
            " VALUES ('NSE_EQ|INE418L01047', 'upstox', 'vendor_adjusted', ?)", (AT,))
        conn.execute("INSERT INTO price_bar VALUES (1, '2026-12-28', 1, 2, 0.5, 1.5, 100)")
    prices = {t: rows for t, rows in _everything(conn).items() if t.startswith("price_")}
    filing_id = conn.execute("SELECT filing_id FROM filing").fetchone()[0]

    outcome = load_seed(conn, newer)
    assert (outcome.filings, outcome.added, outcome.overwritten) == (0, 0, 1)
    assert [tuple(r) for r in conn.execute("SELECT filing_id, period_months FROM filing")] == [(filing_id, 6)]
    assert {tuple(r) for r in conn.execute("SELECT context, value, status FROM filing_fact")} == {
        ("ytd", 80.0, "ok"), ("quarter", None, "not_in_filing"),
    }
    assert conn.execute(
        "SELECT count(*) FROM import_correction WHERE rule = 'period_length_from_filing/1'"
    ).fetchone()[0] == 1
    after = _everything(conn)
    assert {t: rows for t, rows in after.items() if t.startswith("price_")} == prices

    load_seed(conn, newer)
    assert _everything(conn) == after


# --- a newer seed for a store that is already there -------------------------


def _user_rows(conn):
    """What a user's own store holds by now: pulled prices with their source, and a run in the app."""
    source = add_source(conn, "upstox_day", "raw/upstox_day/x.json", "aa", "2026-12-28T18:00:00+05:30")
    with conn:
        conn.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at, source_id)"
            " VALUES ('NSE_EQ|INE418L01047', 'upstox', 'vendor_adjusted', ?, ?)", (AT, source))
        conn.execute("INSERT INTO price_bar VALUES (1, '2026-12-28', 1, 2, 0.5, 1.5, 100)")
        conn.execute("INSERT INTO check_def (check_id, version, title) VALUES ('valuation', 'app/1', 'Valuation')")
    save_run(
        conn,
        RunSpec(company_id=1, check_id="valuation", version="app/1", origin="app", started_at=AT),
        [Answer(company_id=1, check_id="valuation", subject="release/2025-09-30/C",
                subject_date="2025-09-30", computed_at=AT, measures=[Measure("pe", 99.0)],
                inputs=[("source", source)])],
    )


def _versions(tmp_path, held, offered, *, spoil=None):
    """A store on seed `held` with a user's own rows, and a pack `offered` that settles a filing."""
    conn = connect(tmp_path / "t.sqlite")
    load_seed(conn, packmod.write_pack(
        _pack_with_a_filing(held, months=3, facts=[("quarter", 80.0, "ok")], corrected=False),
        tmp_path / "held",
    ))
    _user_rows(conn)
    seed = _pack_with_a_filing(
        offered, months=6, corrected=True,
        facts=[("ytd", 80.0, "ok"), ("quarter", None, "not_in_filing")],
    )
    if spoil:
        spoil(seed)
    return conn, packmod.write_pack(seed, tmp_path / "offered")


@pytest.mark.parametrize("held, offered", [
    ("2026-12-v1", "2026-12-v2"), ("2026-12-v9", "2026-12-v10"), ("2026-12-v10", "2027-01-v1"),
])
def test_a_newer_version_is_loaded_and_what_the_user_has_is_kept(tmp_path, held, offered):
    conn, newer = _versions(tmp_path, held, offered)
    before = _everything(conn)
    assert load_newer_seed(conn, newer).seed_version == offered
    after = _everything(conn)
    assert conn.execute("SELECT period_months FROM filing").fetchone()[0] == 6
    for table in ("price_series", "price_bar", "result", "measure", "result_superseded"):
        assert after[table] == before[table], table
    assert set(before["source"]) < set(after["source"])
    assert set(before["check_run"]) <= set(after["check_run"])
    assert load_newer_seed(conn, newer) is None
    assert _everything(conn) == after


@pytest.mark.parametrize("held, offered", [
    ("2026-12-v2", "2026-12-v2"), ("2026-12-v10", "2026-12-v9"), ("2027-01-v1", "2026-12-v2"),
    ("tiny", "tiny"),
])
def test_the_same_or_an_older_version_does_nothing(tmp_path, held, offered):
    conn, pack = _versions(tmp_path, held, offered)
    before = _everything(conn)
    assert load_newer_seed(conn, pack) is None
    assert _everything(conn) == before


@pytest.mark.parametrize("held, offered", [
    ("2026-12-v1", "2026-12-v2-rc1"), ("mine", "2026-12-v2"), ("2026-12-v1", "2027"),
])
def test_a_version_of_another_form_is_left_alone_not_guessed(tmp_path, held, offered):
    conn, pack = _versions(tmp_path, held, offered)
    before = _everything(conn)
    with pytest.raises(ValueError, match="is not of the form"):
        load_newer_seed(conn, pack)
    assert _everything(conn) == before


def test_a_load_that_fails_in_the_middle_leaves_the_store_as_it_was(tmp_path):
    """The pack's sums are right, and its filings go in, before an answer nothing defines."""
    def spoil(seed):
        seed.add("measure", {"result_key": "2", "name": "undefined", "value": 1.0, "text": None,
                             "status": "ok", "reason": None})
        seed.add("result", dict(seed.rows["result"][0], result_key="2", subject="release/2025-06-30/C"))

    conn, broken = _versions(tmp_path, "2026-12-v1", "2026-12-v2", spoil=spoil)
    before = _everything(conn)
    with pytest.raises(sqlite3.IntegrityError):
        load_newer_seed(conn, broken)
    assert not conn.in_transaction
    assert _everything(conn) == before
