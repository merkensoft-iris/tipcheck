"""What the step-5 tests share: the fixture data folder and a small store that lists its files.

The fixture folder *is* a TipCheck data folder: `fixtures/raw/nse/results-xbrl/<SYMBOL>/<file>.xml`
are results filings as NSE serves them (see `fixtures/README.md`). The store built here lists
NAZARA's and AUBANK's the way the seed lists the 550's — one `filing` per release, its `source`
row's locator the file's place under the data folder — plus the shareholding filings and corporate
actions the valuation reads, copied from the committed seed pack's own rows.
"""

from __future__ import annotations

import csv
import shutil
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
for package in ("tipcheckstore", "tipcheckrecompute", "tipcheckxbrl"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

from tipcheckstore import connect
from tipcheckstore.save import Measure
from tipcheckxbrl.method import Price
from tipcheckxbrl.run import Step1Part

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SEED_DIR = ROOT / "seed" / "2026-12-v2"
AT = "2026-12-14T00:00:00+05:30"
NOW = "2026-12-29T22:00:00+05:30"
URL = "https://nsearchives.nseindia.in/corporate/xbrl/"

NAZARA, AUBANK = 1, 2

# period_end, basis, format, broadcast, file name (None: listed with no XBRL file)
RELEASES = {
    NAZARA: [
        ("2024-06-30", "C", "indas", "2024-08-14T18:20:00+05:30", "INDAS_112296_1226476_14082024062039.xml"),
        ("2024-09-30", "C", "indas", "2024-11-15T16:52:00+05:30", "INDAS_116761_1315191_15112024045205.xml"),
        ("2024-12-31", "C", "indas", "2025-02-14T15:58:00+05:30", "INDAS_120560_1384089_14022025035830.xml"),
        ("2025-03-31", "C", "indas", "2025-05-26T19:52:00+05:30", "INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml"),
        ("2025-06-30", "C", "indas", "2025-08-12T21:33:00+05:30", "INTEGRATED_FILING_INDAS_1510585_12082025093306_WEB.xml"),
        ("2025-09-30", "C", "indas", "2025-11-12T22:46:00+05:30", "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml"),
    ],
    AUBANK: [
        ("2024-09-30", "S", "banking", "2024-10-24T10:28:16+05:30", "BANKING_113156_1286654_24102024102816.xml"),
        ("2025-09-30", "S", "banking", "2025-10-17T21:20:00+05:30", "INTEGRATED_FILING_BANKING_1552947_17102025092000_WEB.xml"),
        ("2025-12-31", "S", "banking", "2026-01-20T19:49:07+05:30", None),
    ],
}
SYMBOLS = {NAZARA: "NAZARA", AUBANK: "AUBANK"}

# as_of, total shares, broadcast — the seed pack's own rows for these dates
SHAREHOLDING = {
    NAZARA: [
        ("2025-03-31", 87616256.0, "2025-04-18T11:01:22+05:30"),
        ("2025-06-30", 92616256.0, "2025-07-21T22:53:47+05:30"),
        ("2025-09-29", 370465024.0, "2025-10-13T12:56:38+05:30"),
        ("2025-09-30", 370465024.0, "2025-10-20T14:42:48+05:30"),
    ],
    AUBANK: [
        ("2025-09-30", 746111222.0, "2025-10-18T16:52:10+05:30"),
    ],
}


def locator(company_id: int, name: str) -> str:
    return f"raw/nse/results-xbrl/{SYMBOLS[company_id]}/{name}"


def filing_id(conn, company_id: int, period_end: str, basis: str) -> int:
    return conn.execute(
        "SELECT filing_id FROM filing WHERE company_id = ? AND kind = 'results' AND period_end = ? AND basis = ?",
        (company_id, period_end, basis),
    ).fetchone()[0]


def add_shareholding(conn, company_id: int, symbol: str, as_of: str, shares: float, broadcast: str) -> None:
    source_id = conn.execute(
        "INSERT INTO source (kind, locator, published_at, fetched_at, outcome)"
        " VALUES ('nse_shp_xbrl', ?, ?, ?, 'content')",
        (f"raw/nse/shp-xbrl/{symbol}/{as_of}.xml", broadcast, AT),
    ).lastrowid
    filing_id = conn.execute(
        "INSERT INTO filing (company_id, kind, period_end, broadcast_at, source_id)"
        " VALUES (?, 'shareholding', ?, ?, ?)",
        (company_id, as_of, broadcast, source_id),
    ).lastrowid
    conn.execute(
        "INSERT INTO shareholding (filing_id, as_of, total_shares, enc_status) VALUES (?, ?, ?, 'no_section')",
        (filing_id, as_of, shares),
    )


def build_store(conn) -> None:
    """Fill a fresh store with the two companies, their filings and their share counts."""
    with conn:
        conn.executemany(
            "INSERT INTO company (company_id, display_name, created_at) VALUES (?,?,?)",
            [(cid, sym, AT) for cid, sym in SYMBOLS.items()],
        )
        conn.executemany(
            "INSERT INTO company_alias (company_id, kind, value) VALUES (?, 'nse_symbol', ?)",
            list(SYMBOLS.items()),
        )
        with open(SEED_DIR / "measure_def.csv", newline="", encoding="utf-8") as f:
            conn.executemany(
                "INSERT INTO measure_def (name, label, unit, check_id, description) VALUES (?,?,?,?,?)",
                [(r["name"], r["label"], r["unit"], r["check_id"], r["description"] or None)
                 for r in csv.DictReader(f)],
            )
        for cid, rows in RELEASES.items():
            for period_end, basis, fmt, broadcast, name in rows:
                if name is None:
                    loc, outcome, detail = (f"(no XBRL file) {SYMBOLS[cid]} {period_end} {basis}", "absent",
                                            "the release was listed with no XBRL file")
                else:
                    loc, outcome, detail = locator(cid, name), "content", URL + name
                source_id = conn.execute(
                    "INSERT INTO source (kind, locator, published_at, fetched_at, outcome, detail)"
                    " VALUES ('nse_results_xbrl', ?, ?, ?, ?, ?)",
                    (loc, broadcast, AT, outcome, detail),
                ).lastrowid
                conn.execute(
                    "INSERT INTO filing (company_id, kind, period_end, period_months, basis, xbrl_format,"
                    " broadcast_at, source_id) VALUES (?, 'results', ?, 3, ?, ?, ?, ?)",
                    (cid, period_end, basis, fmt, broadcast, source_id),
                )
            for as_of, shares, broadcast in SHAREHOLDING[cid]:
                add_shareholding(conn, cid, SYMBOLS[cid], as_of, shares, broadcast)
        ca_source = conn.execute(
            "INSERT INTO source (kind, locator, fetched_at) VALUES ('study_file', 'factors.py', ?)", (AT,)
        ).lastrowid
        conn.execute(
            "INSERT INTO corporate_action (company_id, ex_date, kind, ratio_num, ratio_den, detail, source_id)"
            " VALUES (?, '2025-09-26', 'split', 4, 1, 'x4', ?)",
            (NAZARA, ca_source),
        )


class Closes:
    """A stand-in for the price layer: v4's closes for NAZARA, and a series id per pull."""

    reason = "no close in the test's price list"

    def __init__(self, closes: dict[str, tuple[str, float]], series_id: int | None = None):
        self.closes, self.series_id = closes, series_id

    def close_before(self, company_id, day):
        hit = self.closes.get(day)
        return None if hit is None else Price(hit[0], hit[1], self.series_id)


class Direction:
    """A stand-in for step 1: the headline v4 recorded, with one step-1 measure."""

    params = {"flat_band_pct": 5.0}

    def __init__(self, directions: dict[str, str | None]):
        self.directions = directions

    def part(self, conn, company_id, period_end, basis):
        if period_end not in self.directions:
            return None
        direction = self.directions[period_end]
        return Step1Part(direction, measures=(Measure("direction", text=direction or "not judged"),),
                         code=direction)


# The fixtures every test module imports. They live here, not in a conftest.py, because the
# repository's one-command pytest run imports a package's `conftest` by name, and this one must
# never stand in for another package's.

@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Nothing in these tests may reach NSE, or anything else."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture
def xbrl_store(tmp_path):
    conn = connect(tmp_path / "tipcheck.sqlite")
    build_store(conn)
    return conn


@pytest.fixture
def data_dir(tmp_path):
    """A copy of the fixture data folder, so a test may add or remove a file."""
    target = tmp_path / "data"
    shutil.copytree(FIXTURES / "raw", target / "raw")
    return target
