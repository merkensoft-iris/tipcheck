"""Loading a pack: everything goes through the save routine, so the second load writes nothing."""

from __future__ import annotations

from tipcheckstore import connect, pack as packmod
from tipcheckstore.loadseed import load_seed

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
    import pytest

    out = packmod.write_pack(tiny_pack(), tmp_path / "seed")
    (out / "result.csv").write_text("result_key\nbroken\n", encoding="utf-8")
    with pytest.raises(packmod.PackError):
        load_seed(connect(tmp_path / "t.sqlite"), out)
