"""Step 6's read of one shareholding XBRL file: v5's parse, giving back the rows the seed loaded, and
`fill`, which completes only a row the seed could not read."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pytest

from recomputetest import add_shareholding_filing
from tipcheckrecompute.shp import NotShp, disagreements, fill, read_shp

FIXTURES = Path(__file__).parent / "fixtures" / "raw" / "nse" / "shp-xbrl" / "NAZARA"

# What the seed loaded for each (seed/2026-12-v2, from v5's shp/NAZARA.json).
SEEDED = {
    "SHP_193282_1281195_20102024010315_WEB.xml": dict(
        as_of="2024-09-30", total_shares=76541640.0, promoter_shares=7693546.0,
        promoter_pct=10.051451732677794, enc_status="number", enc_shares=0.0, pledge_shares=None,
        ndu_shares=None, other_enc_shares=None, taxonomy="in-bse-shp-2022-09-30.xsd"),
    "SHP_1489937_21072025105342_WEB.xml": dict(
        as_of="2025-06-30", total_shares=92616256.0, promoter_shares=7693546.0,
        promoter_pct=8.306906727043684, enc_status="declared_none", enc_shares=0.0, pledge_shares=None,
        ndu_shares=None, other_enc_shares=None, taxonomy="in-bse-shp-2025-05-31.xsd"),
    "SHP_1724573_16092026032612_WEB.xml": dict(
        as_of="2026-06-30", total_shares=370465024.0, promoter_shares=126881212.0,
        promoter_pct=34.24917435660539, enc_status="number", enc_shares=113699640.0,
        pledge_shares=113699640.0, ndu_shares=None, other_enc_shares=None, taxonomy="in-bse-shp-2025-10-31.xsd"),
    "SHP_1743114_21102026050339_WEB.xml": dict(
        as_of="2026-09-30", total_shares=384696024.0, promoter_shares=130727212.0,
        promoter_pct=33.981950382726076, enc_status="number", enc_shares=114699640.0,
        pledge_shares=114699640.0, ndu_shares=None, other_enc_shares=None, taxonomy="in-bse-shp-2025-10-31.xsd"),
}


@pytest.mark.parametrize("name", sorted(SEEDED))
def test_a_file_reads_as_the_row_the_seed_loaded_for_it(name):
    read = asdict(read_shp(FIXTURES / name))
    assert read.pop("promoter_pct") == pytest.approx(SEEDED[name]["promoter_pct"])
    assert read == {k: v for k, v in SEEDED[name].items() if k != "promoter_pct"}


def test_something_that_is_not_an_xbrl_instance_is_not_read(tmp_path):
    page = tmp_path / "blocked.xml"
    page.write_text("<html><body>Access denied</body></html>")
    with pytest.raises(NotShp):
        read_shp(page)
    page.write_text("not xml at all")
    with pytest.raises(NotShp):
        read_shp(page)


def test_fill_completes_a_row_the_seed_could_not_read_and_nothing_else(store):
    unread = add_shareholding_filing(store, 1, "2026-09-30", "2026-10-21T17:03:47+05:30",
                                     promoter_pct=33.98, enc_status="no_file")
    seen = add_shareholding_filing(store, 1, "2026-06-30", "2026-09-18T12:04:35+05:30",
                                   total_shares=1.0, promoter_shares=1.0, enc_status="declared_none", enc_shares=0.0)
    read = read_shp(FIXTURES / "SHP_1743114_21102026050339_WEB.xml")
    assert fill(store, unread, read) is True
    row = store.execute("SELECT * FROM shareholding WHERE filing_id = ?", (unread,)).fetchone()
    assert (row["as_of"], row["total_shares"], row["enc_status"], row["enc_shares"]) == (
        "2026-09-30", 384696024.0, "number", 114699640.0)
    assert row["promoter_pct"] == pytest.approx(33.98195038)
    assert fill(store, unread, read) is False  # read now: never changed again

    assert fill(store, seen, read) is False
    row = store.execute("SELECT * FROM shareholding WHERE filing_id = ?", (seen,)).fetchone()
    assert (row["total_shares"], row["enc_status"]) == (1.0, "declared_none")
    assert disagreements(row, read)[:2] == [
        "as_of '2026-06-30' in the store, '2026-09-30' in the file",
        "total_shares 1.0 in the store, 384696024.0 in the file",
    ]
