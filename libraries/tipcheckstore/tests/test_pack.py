"""The seed pack format: written sorted and hashed, read back, and checked before it is trusted."""

from __future__ import annotations

import pytest

from tipcheckstore import pack as packmod


def a_pack() -> packmod.SeedPack:
    seed = packmod.SeedPack(version="test-v1")
    seed.add("company", {"company_key": "NAZARA", "display_name": "NAZARA", "sector": None,
                         "industry": None, "created_at": "2026-12-14T00:00:00+05:30"})
    seed.add("company", {"company_key": "AETHER", "display_name": "AETHER", "sector": "Chemicals",
                         "industry": None, "created_at": "2026-12-14T00:00:00+05:30"})
    return seed


def test_a_pack_round_trips(tmp_path):
    packmod.write_pack(a_pack(), tmp_path / "seed")
    read = packmod.read_pack(tmp_path / "seed")
    assert read.version == "test-v1"
    assert [row["company_key"] for row in read.rows["company"]] == ["AETHER", "NAZARA"]
    assert read.manifest["tables"]["company"] == 2


def test_an_empty_table_still_gets_its_file_and_its_header(tmp_path):
    out = packmod.write_pack(a_pack(), tmp_path / "seed")
    text = (out / "measure.csv").read_text(encoding="utf-8")
    assert text == "result_key,name,value,text,status,reason\n"


def test_writing_twice_gives_the_same_bytes(tmp_path):
    first = packmod.write_pack(a_pack(), tmp_path / "a")
    second = packmod.write_pack(a_pack(), tmp_path / "b")
    assert (first / "SHA256SUMS").read_bytes() == (second / "SHA256SUMS").read_bytes()


def test_row_order_in_memory_does_not_change_the_bytes(tmp_path):
    forwards = packmod.write_pack(a_pack(), tmp_path / "a")
    backwards = a_pack()
    backwards.rows["company"].reverse()
    assert (forwards / "SHA256SUMS").read_bytes() == (
        packmod.write_pack(backwards, tmp_path / "b") / "SHA256SUMS"
    ).read_bytes()


def test_a_tampered_file_is_caught_before_anything_is_loaded(tmp_path):
    out = packmod.write_pack(a_pack(), tmp_path / "seed")
    (out / "company.csv").write_text("company_key,display_name\nNAZARA,NAZARA\n", encoding="utf-8")
    with pytest.raises(packmod.PackError):
        packmod.read_pack(out)


def test_a_missing_file_is_caught(tmp_path):
    out = packmod.write_pack(a_pack(), tmp_path / "seed")
    (out / "measure.csv").unlink()
    with pytest.raises(packmod.PackError):
        packmod.read_pack(out)


def test_a_pack_with_no_sums_is_not_loaded(tmp_path):
    out = packmod.write_pack(a_pack(), tmp_path / "seed")
    (out / packmod.SUMS).unlink()
    with pytest.raises(packmod.PackError):
        packmod.read_pack(out)


def test_an_empty_cell_is_not_there_rather_than_zero():
    assert packmod.number("") is None
    assert packmod.number("0") == 0.0
    assert packmod.text("") is None
    assert packmod.integer("") is None


def test_a_float_survives_the_round_trip_exactly(tmp_path):
    seed = packmod.SeedPack(version="test-v1")
    seed.add("measure", {"result_key": "1", "name": "pe", "value": 134.44760389752298,
                         "text": None, "status": "ok", "reason": None})
    out = packmod.write_pack(seed, tmp_path / "seed")
    assert packmod.number(packmod.read_pack(out).rows["measure"][0]["value"]) == 134.44760389752298
