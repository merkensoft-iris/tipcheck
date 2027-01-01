"""Which sector index a company is read against: NSE's index of its own whole sector, or none."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

import upstoxtest  # noqa: F401  (puts the libraries on the path)
from tipcheckstore import connect
from upstoxday import BENCHMARKS, SECTOR_INDICES, company_sector, folder_name

COMPANIES = Path(__file__).resolve().parents[3] / "seed" / "2026-12-v2" / "company.csv"


def test_every_sector_index_has_a_route_and_a_folder_of_its_own():
    routes = [index.route for index in SECTOR_INDICES.values()]
    assert all(BENCHMARKS[index.route] == index.key for index in SECTOR_INDICES.values())
    assert len(set(routes)) == len(SECTOR_INDICES) == len({folder_name(index.key) for index in SECTOR_INDICES.values()})
    assert set(BENCHMARKS) == {"niftybees", "nifty-50", *routes}


@pytest.mark.skipif(not COMPANIES.is_file(), reason="the committed seed pack is not here")
def test_the_sectors_are_spelled_as_the_store_spells_them():
    with open(COMPANIES, newline="", encoding="utf-8") as handle:
        held = {row["sector"] for row in csv.DictReader(handle)}
    assert set(SECTOR_INDICES) <= held


@pytest.mark.parametrize("sector, in_store, index", [
    ("Information Technology", "Information Technology", "Nifty IT"),
    ("Oil, Gas & Consumable Fuels", "Oil, Gas & Consumable Fuels", "Nifty Oil & Gas"),  # NSE's own commas
    ("Capital Goods", "Capital Goods", None),
    ("unmapped", None, None), ("", None, None), (None, None, None),
])
def test_a_companys_sector_and_its_index(tmp_path, sector, in_store, index):
    conn = connect(tmp_path / "tipcheck.sqlite")
    with conn:
        cid = conn.execute("INSERT INTO company (display_name, sector, created_at) VALUES ('MADEUP', ?, '2026-12-01')",
                           (sector,)).lastrowid
    found = company_sector(conn, cid)
    assert (found[0], found[1] and found[1].name) == (in_store, index)
    assert company_sector(conn, 999) == (None, None)
    conn.close()
