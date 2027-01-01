"""Running the checks through the sidecar, in this process, over a store built from the committed seed,
with nsefilings replaced by a stand-in that serves the fixture filings (step 5's results files, step
6's shareholding files): loopback is the only network."""

from __future__ import annotations

import http.client
import json
import shutil
import socket
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sidecartest import ROOT, SEED_DIR
from tipcheckchecks.nsearchive import archive_file_ok
from tipcheckstore import connect, read
from tipcheckstore.loadseed import load_seed
from tipchecksidecar.checks import NO_NSEFILINGS, CheckRuns
from tipchecksidecar.server import Sidecar
from tipchecksidecar.store import READY, StoreState

pytestmark = pytest.mark.skipif(not SEED_DIR.is_dir(), reason="the committed seed pack is not here")

TOKEN = "s" * 40
IST = timezone(timedelta(hours=5, minutes=30))
FIXTURES = (
    ROOT / "libraries" / "tipcheckxbrl" / "tests" / "fixtures" / "raw",
    ROOT / "libraries" / "tipcheckrecompute" / "tests" / "fixtures" / "raw",
)
PREFIX = "https://nsearchives.nseindia.in/corporate/xbrl/"


@dataclass(frozen=True)
class Got:
    body: bytes


@dataclass(frozen=True)
class Failed:
    reason: str


class FakeNse:
    """nsefilings' shape and its client's `get`, serving the fixture filings; `hold` makes every
    request wait for it. Every URL asked is in `urls`."""

    def __init__(self, state_dir: Path):
        self.asked: list[str] = []
        self.urls: list[str] = []
        self.hold: threading.Event | None = None
        self.client = SimpleNamespace(
            Got=Got, NotFound=type("NotFound", (), {}), Failed=Failed, Refused=type("Refused", (Exception,), {}),
            MarketHours=type("MarketHours", (Exception,), {}), ARCHIVE_PREFIX=PREFIX, REF_INTEGRATED="https://www.nseindia.in/companies-listing/corporate-integrated-filing",
            archive_url_ok=lambda url: url.startswith(PREFIX), state_dir=lambda: state_dir)

    def get(self, url, referer):
        if self.hold is not None:
            assert self.hold.wait(10)
        self.urls.append(url)
        name = url.rsplit("/", 1)[-1]
        self.asked.append(name)
        found = [path for root in FIXTURES for path in root.rglob(name)]
        return Got(found[0].read_bytes()) if found else Failed("not among the fixtures")


@pytest.fixture(autouse=True)
def loopback_only(monkeypatch):
    real = socket.socket.connect

    def connect_(self, address):
        if not (isinstance(address, tuple) and address[0] == "127.0.0.1"):
            raise AssertionError("a test tried to leave this computer")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect_)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    db = tmp_path_factory.mktemp("template") / "tipcheck.sqlite"
    conn = connect(db)
    load_seed(conn, SEED_DIR)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return db


class Served:
    def __init__(self, folder: Path, template: Path, nse: FakeNse | None):
        self.db = folder / "tipcheck.sqlite"
        shutil.copy(template, self.db)
        self.nse, self.log = nse, []
        runs = CheckRuns(self.db, nse=nse, nse_cli=nse, now=lambda: "2026-12-29T22:00:00+05:30",
                         clock=lambda: datetime(2026, 12, 29, 21, 0, tzinfo=IST), log=self.log.append)
        self.server = Sidecar(("127.0.0.1", 0), TOKEN, StoreState(db=self.db, seed=SEED_DIR, state=READY),
                              log=lambda line: None, checks=runs)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()
        with connect(self.db) as conn:
            self.nazara = read.find_company(conn, "NAZARA")[0]["company_id"]

    def call(self, path, method="GET"):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        try:
            conn.request(method, path, headers={"X-Sidecar-Token": TOKEN})
            answer = conn.getresponse()
            return answer.status, json.loads(answer.read())
        finally:
            conn.close()

    def wait(self, company_id):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            status, body = self.call(f"/companies/{company_id}/checks")
            assert status == 200, body
            if body["progress"] and not body["progress"]["running"]:
                return body
            time.sleep(0.05)
        raise AssertionError("the run never finished")

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


@pytest.fixture
def served(tmp_path, template):
    served = Served(tmp_path, template, FakeNse(tmp_path / "nsefilings-state"))
    yield served
    served.close()


def test_before_a_run_the_checks_are_listed_with_no_progress(served):
    status, body = served.call(f"/companies/{served.nazara}/checks")
    assert status == 200
    assert body["cards"][0] == "results_quality" and len(body["cards"]) == 8
    assert body["registered"] == [{"check_id": "results_quality", "title": "How good the latest quarter really is",
                                   "card_order": 1, "version": "1.0.0"},
                                  {"check_id": "price_reaction", "title": "How price took past results",
                                   "card_order": 2, "version": "1.0.0"},
                                  {"check_id": "shareholding", "title": "Who owns it, and what is pledged",
                                   "card_order": 3, "version": "1.0.0"},
                                  {"check_id": "breakouts", "title": "Breakouts out of a base, and whether they held",
                                   "card_order": 4, "version": "1.0.0"},
                                  {"check_id": "vs_market", "title": "How it has done against the market",
                                   "card_order": 5, "version": "1.0.0"},
                                  {"check_id": "valuation", "title": "What it costs against what it earns",
                                   "card_order": 6, "version": "1.0.0"},
                                  {"check_id": "balance_sheet", "title": "Borrowings, cash and receivables",
                                   "card_order": 7, "version": "1.0.0"},
                                  {"check_id": "risks_news", "title": "Risks and news", "card_order": 8, "version": "1.0.0"}]
    assert body["progress"] is None
    assert body["latest_runs"]["results_quality"]["origin"] == "study_import"


def test_a_run_is_started_followed_and_lands_in_the_report(served):
    status, body = served.call(f"/companies/{served.nazara}/checks/run", "POST")
    assert status == 200
    assert [s["check_id"] for s in body["progress"]["steps"]] == ["results_quality", "price_reaction", "shareholding", "breakouts", "vs_market", "valuation", "balance_sheet", "risks_news"]
    done = served.wait(served.nazara)
    quality, reaction, shareholding, breakouts, market, valuation, balance, risks = done["progress"]["steps"]
    for check in (reaction, breakouts, market, valuation):
        assert check["state"] == "cant_run" and check["reason"] == "no day prices are held for this company"
    assert quality["state"] == "partial" and quality["said"].startswith("1 of 23 quarters since 2018 read.")
    assert shareholding["state"] == "partial"
    assert balance["state"] == "partial" and balance["said"].startswith("5 of 23 releases since 2018 read.")
    assert risks["state"] == "partial"
    for check_id in ("results_quality", "shareholding", "balance_sheet", "risks_news"):
        assert done["latest_runs"][check_id]["origin"] == "app"
    # the results files fetched once in the run, though two checks read them; the shareholding files once
    xbrl = [url for url in served.nse.urls if url.startswith(PREFIX)]  # NSE's public archive, never its /api/
    assert len([url for url in xbrl if not url.rsplit("/", 1)[-1].startswith("SHP_")]) == 23
    assert len([url for url in xbrl if url.rsplit("/", 1)[-1].startswith("SHP_")]) == 38
    rest = served.nse.urls[len(xbrl):]  # then risks and news' three files, under the archive too
    assert len(rest) == 3 and all(archive_file_ok(url) for url in rest)
    assert (served.db.parent / "raw/nse/results-xbrl/NAZARA").is_dir()  # the data folder beside the store
    assert (served.db.parent / "raw/nse/shp-xbrl/NAZARA").is_dir()

    status, report = served.call(f"/companies/{served.nazara}/report")
    card = report["report"]["results_quality"]
    assert card["run"]["version"] == "1.0.0"
    answered = next(a for a in card["releases"] if a["result"]["subject"] == "release/2025-09-30/C")
    assert answered["result"]["version"] == "1.0.0"
    assert served.log and ("results_quality partial, price_reaction cant_run, shareholding partial, breakouts cant_run,"
                           " vs_market cant_run, valuation cant_run, balance_sheet partial, risks_news partial") in served.log[-1]


def test_a_second_run_while_one_goes_is_turned_away(served):
    served.nse.hold = threading.Event()
    assert served.call(f"/companies/{served.nazara}/checks/run", "POST")[0] == 200
    status, body = served.call(f"/companies/{served.nazara}/checks/run", "POST")
    assert (status, body["error"]) == (409, "checks_running")
    deadline = time.monotonic() + 30
    while True:  # the run reaches its fetch, and waits there
        _, running = served.call(f"/companies/{served.nazara}/checks")
        step = running["progress"]["steps"][0]
        if (step["doing"] or "").startswith("Fetching 23 results filings") or time.monotonic() > deadline:
            break
        time.sleep(0.02)
    assert running["progress"]["running"] and step["state"] == "running"
    assert step["doing"].startswith("Fetching 23 results filings")
    served.nse.hold.set()
    served.wait(served.nazara)
    assert served.call(f"/companies/{served.nazara}/checks/run", "POST")[0] == 200
    served.wait(served.nazara)


def test_without_nsefilings_the_run_says_so(tmp_path, template):
    served = Served(tmp_path, template, None)
    try:
        served.call(f"/companies/{served.nazara}/checks/run", "POST")
        steps = served.wait(served.nazara)["progress"]["steps"]
        fetching = [s for s in steps if s["check_id"] in ("results_quality", "shareholding", "balance_sheet")]
        assert len(fetching) == 3
        for step in fetching:  # results quality, shareholding and the balance sheet, which fetch
            assert step["state"] == "cant_run" and NO_NSEFILINGS in step["said"], step["check_id"]
        risks = next(s for s in steps if s["check_id"] == "risks_news")  # reads what is held, and says why
        assert risks["state"] == "partial" and NO_NSEFILINGS in risks["reason"]
    finally:
        served.close()


@pytest.mark.parametrize("path, method, status, error", [
    ("/companies/999999/checks/run", "POST", 404, "no_such_company"),
    ("/companies/999999/checks", "GET", 404, "no_such_company"),
    ("/companies/1/checks/run", "GET", 405, "method_not_allowed"),
    ("/companies/1/checks", "POST", 405, "method_not_allowed"),
])
def test_what_is_refused(served, path, method, status, error):
    got, body = served.call(path, method)
    assert (got, body["error"]) == (status, error)
