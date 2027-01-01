"""What the checks' tests share: a store loaded from the committed seed pack, a data folder, and a
stand-in for nsefilings that answers from the fixture filings (step 5's results files, step 6's
shareholding files) and never opens a connection.

The seed is loaded once per session into a template file and copied for each test, so a test may
write whatever it likes. The data folder starts empty: whatever a run reads, it fetched.

These live here rather than in conftest.py for the reason the other packages give: the repository's
one-command pytest run imports a package's `conftest` by name.
"""

from __future__ import annotations

import shutil
import socket
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
for package in (
    "tipcheckstore", "tipcheckrecompute", "tipcheckxbrl", "upstoxday", "nsebhavcopy", "tipcheckmarket", "tipcheckchecks",
):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

from tipcheckstore import connect, read  # noqa: E402
from tipcheckstore.loadseed import load_seed  # noqa: E402
from tipcheckxbrl.run import IST  # noqa: E402

SEED_DIR = ROOT / "seed" / "2026-12-v2"
FIXTURES = (
    ROOT / "libraries" / "tipcheckxbrl" / "tests" / "fixtures" / "raw",
    ROOT / "libraries" / "tipcheckrecompute" / "tests" / "fixtures" / "raw",
)
PREFIX = "https://nsearchives.nseindia.in/corporate/xbrl/"
NOW = "2026-12-29T22:00:00+05:30"

needs_seed = pytest.mark.skipif(not SEED_DIR.is_dir(), reason="the committed seed pack is not here")


def evening() -> datetime:
    return datetime(2026, 12, 29, 21, 0, tzinfo=IST)  # a Tuesday, after the host's quiet hours


def working_hours() -> datetime:
    return datetime(2026, 12, 29, 11, 0, tzinfo=IST)


def company(conn, symbol: str) -> int:
    return read.find_company(conn, symbol)[0]["company_id"]


@dataclass(frozen=True)
class Got:
    body: bytes


@dataclass(frozen=True)
class NotFound:
    pass


@dataclass(frozen=True)
class Failed:
    reason: str


class Refused(Exception):
    pass


class MarketHours(Exception):
    pass


class FakeNse:
    """nsefilings' shape (`client`) and its client's `get` in one, answering from the fixture filings:
    a file among them is served, any other one fails, and `answers` can say otherwise for a file by
    name. It is handed to a run as both `nse` and `nse_cli`; every URL asked is in `urls`."""

    def __init__(self, state_dir: Path, answers: dict[str, object] | None = None):
        self.asked: list[str] = []
        self.urls: list[str] = []
        self.answers = answers or {}
        self.client = SimpleNamespace(
            Got=Got, NotFound=NotFound, Failed=Failed, Refused=Refused, MarketHours=MarketHours,
            ARCHIVE_PREFIX=PREFIX, REF_INTEGRATED="https://www.nseindia.in/companies-listing/corporate-integrated-filing",
            archive_url_ok=lambda url: url.startswith(PREFIX), state_dir=lambda: state_dir,
        )

    def get(self, url, referer):
        self.urls.append(url)
        name = url.rsplit("/", 1)[-1]
        self.asked.append(name)
        answer = self.answers.get(name)
        if isinstance(answer, Exception):
            raise answer
        if answer is not None:
            return answer
        found = [path for root in FIXTURES for path in root.rglob(name)]
        return Got(found[0].read_bytes()) if found else Failed("not among the fixtures")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Nothing in these tests may reach NSE, or anything else."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(scope="session")
def seeded_template(tmp_path_factory):
    db = tmp_path_factory.mktemp("template") / "tipcheck.sqlite"
    conn = connect(db)
    load_seed(conn, SEED_DIR)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return db


@pytest.fixture
def store(seeded_template, tmp_path):
    db = tmp_path / "tipcheck.sqlite"
    shutil.copy(seeded_template, db)
    conn = connect(db)
    yield conn
    conn.close()


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "data"


@pytest.fixture
def nse(tmp_path):
    return FakeNse(tmp_path / "nsefilings-state")
