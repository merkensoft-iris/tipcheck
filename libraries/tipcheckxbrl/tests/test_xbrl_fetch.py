"""The re-fetch: what it asks for, what it records, and that a refusal stops it.

nsefilings is not in this repository, so these tests hand the fetch a stand-in with nsefilings'
shape — its `client` (Got, NotFound, Failed, Refused, MarketHours, archive_url_ok, state_dir) and a
`Client` whose `get` answers from the fixture files and never opens a connection. The stand-in's
`harvest.download` asks the download API first, as nsefilings' does, so a fetch that used it would
be seen asking `/api/`.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from xbrltest import FIXTURES, NAZARA, locator
from xbrltest import data_dir, no_network, xbrl_store  # noqa: F401  (pytest fixtures)
from tipcheckxbrl import fetch as fetching
from tipcheckxbrl.run import IST

PREFIX = "https://nsearchives.nseindia.in/corporate/xbrl/"


def evening() -> datetime:
    return datetime(2026, 12, 29, 21, 0, tzinfo=IST)   # a Tuesday, after the host's quiet hours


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


class FakeClient:
    """nsefilings' `Client.get`: `answers` maps a file name to what NSE says (default: the file).
    Every URL asked is in `urls`, and each archive file's name in `asked`."""

    def __init__(self, answers: dict[str, object]):
        self.answers, self.urls, self.asked = answers, [], []

    def get(self, url: str, referer: str):
        self.urls.append(url)
        if not url.startswith(PREFIX):
            return Failed("http 0: the stand-in serves the archive only")
        name = url.rsplit("/", 1)[-1]
        self.asked.append(name)
        answer = self.answers.get(name, "file")
        if isinstance(answer, Exception):
            raise answer
        if answer == "file":
            found = list(FIXTURES.rglob(name))
            return Got(found[0].read_bytes()) if found else Failed("not among the fixtures")
        return answer


def fake_nse(tmp_path: Path, answers: dict[str, object]):
    """A stand-in nsefilings and its client; the fetch is handed both (`cli=nse.cli`)."""
    cli = FakeClient(answers)

    def download(cli, url, path):  # nsefilings' own: the download API first, then the archive
        res = cli.get("https://www.nseindia.in/api/download_xbrl?fileUrl=" + url, "")
        if not isinstance(res, Got):
            res = cli.get(url, "")
        if isinstance(res, Got):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(res.body)
        return res

    client = SimpleNamespace(
        Got=Got, NotFound=NotFound, Failed=Failed, Refused=Refused, MarketHours=MarketHours,
        ARCHIVE_PREFIX=PREFIX, REF_INTEGRATED="https://www.nseindia.in/companies-listing/corporate-integrated-filing",
        archive_url_ok=lambda url: url.startswith(PREFIX), state_dir=lambda: tmp_path / "nsefilings-state",
    )
    return SimpleNamespace(client=client, harvest=SimpleNamespace(download=download), cli=cli), cli.asked


def _sources(xbrl_store, outcome: str) -> list:
    return xbrl_store.execute(
        "SELECT * FROM source WHERE kind = 'nse_results_xbrl' AND outcome = ? AND fetched_at > '2026-12-15'"
        " ORDER BY source_id", (outcome,)).fetchall()


def test_it_asks_only_for_listed_files_not_yet_on_disk(xbrl_store, data_dir):
    files = fetching.wanted(xbrl_store, data_dir, ["NAZARA"])
    assert [w.locator for w in files] == [locator(NAZARA, "INDAS_112296_1226476_14082024062039.xml")]
    assert files[0].url == PREFIX + "INDAS_112296_1226476_14082024062039.xml"
    empty = data_dir.parent / "empty"
    assert len(fetching.wanted(xbrl_store, empty, None)) == 8        # both companies; the file-less row is not asked
    assert len(fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-01-01", until="2025-06-30")) == 2
    assert len(fetching.wanted(xbrl_store, empty, None, limit=3)) == 3


def test_a_fetched_file_lands_in_the_data_folder_with_a_source_row(xbrl_store, data_dir, tmp_path):
    empty = tmp_path / "fresh"
    nse, asked = fake_nse(tmp_path, {})
    files = fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30")
    report = fetching.fetch(xbrl_store, empty, files, nse, cli=nse.cli, clock=evening, now=lambda: "2026-12-29T22:00:00+05:30")
    assert report.exit_code == fetching.EXIT_OK
    assert asked == ["INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml"]
    landed = empty / locator(NAZARA, "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml")
    assert landed.is_file()
    (row,) = _sources(xbrl_store, "content")
    assert row["sha256"] == "22a1fb19f599d2dcbf3e021f06f212667ddc8e702d4a8b6647371ab27b96c18c"
    assert row["locator"] == locator(NAZARA, "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml")
    assert fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30") == []


def test_a_404_is_recorded_and_not_asked_again_and_a_failure_is(xbrl_store, data_dir, tmp_path):
    nse, asked = fake_nse(tmp_path, {"INDAS_112296_1226476_14082024062039.xml": NotFound()})
    report = fetching.fetch(xbrl_store, data_dir, fetching.wanted(xbrl_store, data_dir, ["NAZARA"]), nse, cli=nse.cli, clock=evening)
    assert report.absent == [locator(NAZARA, "INDAS_112296_1226476_14082024062039.xml")]
    assert "404" in _sources(xbrl_store, "absent")[0]["detail"]
    assert fetching.wanted(xbrl_store, data_dir, ["NAZARA"]) == []

    empty = tmp_path / "fresh"
    nse, _ = fake_nse(tmp_path, {"INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml": Failed("rc=28 http=0")})
    report = fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30"), nse, cli=nse.cli, clock=evening)
    assert report.exit_code == fetching.EXIT_TRANSIENT
    assert len(fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30")) == 1


def test_the_first_refusal_stops_the_fetch_and_writes_nothing(xbrl_store, tmp_path):
    empty = tmp_path / "fresh"
    first = "INDAS_116761_1315191_15112024045205.xml"
    nse, asked = fake_nse(tmp_path, {first: Refused("http 403")})
    files = fetching.wanted(xbrl_store, empty, ["NAZARA"])
    report = fetching.fetch(xbrl_store, empty, files, nse, cli=nse.cli, clock=evening)
    assert report.exit_code == fetching.EXIT_REFUSED
    assert asked == ["INDAS_112296_1226476_14082024062039.xml", first]   # nothing after the refusal
    assert len(_sources(xbrl_store, "refused")) == 1
    assert not (empty / locator(NAZARA, first)).exists()


def test_a_refusal_that_cannot_be_recorded_still_stops_the_fetch(xbrl_store, tmp_path, monkeypatch):
    """A store that will not take the `refused` row (locked by another writer, say) must not turn the
    refusal into an error: the run stops, and says it was refused, either way."""
    real = fetching._record

    def locked(conn, want, at, outcome, sha, detail):
        if outcome == "refused":
            raise sqlite3.OperationalError("database is locked")
        real(conn, want, at, outcome, sha, detail)

    monkeypatch.setattr(fetching, "_record", locked)
    empty = tmp_path / "fresh"
    first = "INDAS_112296_1226476_14082024062039.xml"
    nse, asked = fake_nse(tmp_path, {first: Refused("http 403")})
    report = fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"]), nse, cli=nse.cli, clock=evening)
    assert report.exit_code == fetching.EXIT_REFUSED and "http 403" in report.refused
    assert asked == [first]


def test_only_nses_public_archive_is_asked_never_its_api(xbrl_store, tmp_path):
    empty = tmp_path / "fresh"
    nse, asked = fake_nse(tmp_path, {"INDAS_112296_1226476_14082024062039.xml": NotFound(),
                                     "INDAS_116761_1315191_15112024045205.xml": Failed("rc=28 http=0")})
    report = fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"]), nse, cli=nse.cli, clock=evening)
    assert report.fetched and report.absent and report.failed
    assert nse.cli.urls and all(url.startswith(PREFIX) for url in nse.cli.urls), nse.cli.urls
    assert len(nse.cli.urls) == len(asked) == report.asked   # one request per file, none to the API after a miss


def test_a_block_page_is_a_refusal_and_nothing_is_written(xbrl_store, tmp_path):
    empty = tmp_path / "fresh"
    first = "INDAS_112296_1226476_14082024062039.xml"
    nse, asked = fake_nse(tmp_path, {first: Got(b"<!DOCTYPE html><html><body>Access Denied</body></html>")})
    report = fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"]), nse, cli=nse.cli, clock=evening)
    assert report.exit_code == fetching.EXIT_REFUSED and asked == [first]
    assert "not XBRL" in _sources(xbrl_store, "refused")[0]["detail"]
    assert not (empty / locator(NAZARA, first)).exists() and not list(empty.rglob("*.part"))


def test_a_file_is_written_whole_through_a_part_file(xbrl_store, tmp_path, monkeypatch):
    empty = tmp_path / "fresh"
    nse, _ = fake_nse(tmp_path, {})
    moved: list[tuple[str, str]] = []
    real = fetching.os.replace
    monkeypatch.setattr(fetching.os, "replace", lambda a, b: (moved.append((Path(a).name, Path(b).name)), real(a, b)))
    fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30"), nse, cli=nse.cli, clock=evening)
    name = "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml"
    assert moved == [(name + ".part", name)]
    assert not list(empty.rglob("*.part"))


def test_market_hours_stop_the_fetch(xbrl_store, tmp_path):
    nse, asked = fake_nse(tmp_path, {"INDAS_112296_1226476_14082024062039.xml": MarketHours("08:00-15:45 IST")})
    report = fetching.fetch(xbrl_store, tmp_path / "fresh", fetching.wanted(xbrl_store, tmp_path / "fresh", ["NAZARA"]), nse, cli=nse.cli, clock=evening)
    assert report.exit_code == fetching.EXIT_MARKET_HOURS
    assert len(asked) == 1


def test_a_link_outside_nses_archive_is_never_requested(xbrl_store, data_dir, tmp_path):
    with xbrl_store:
        xbrl_store.execute("UPDATE source SET detail = 'https://example.com/x.xml'"
                      " WHERE locator = ?", (locator(NAZARA, "INDAS_112296_1226476_14082024062039.xml"),))
    nse, asked = fake_nse(tmp_path, {})
    report = fetching.fetch(xbrl_store, data_dir, fetching.wanted(xbrl_store, data_dir, ["NAZARA"]), nse, cli=nse.cli, clock=evening)
    assert asked == []
    assert report.failed and report.asked == 0


def test_another_nsefilings_run_holding_the_lock_stops_this_one(xbrl_store, data_dir, tmp_path):
    import fcntl
    nse, asked = fake_nse(tmp_path, {})
    lock_path = tmp_path / "nsefilings-state" / "run.lock"
    lock_path.parent.mkdir(parents=True)
    with open(lock_path, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        report = fetching.fetch(xbrl_store, data_dir, fetching.wanted(xbrl_store, data_dir, ["NAZARA"]), nse, cli=nse.cli, clock=evening)
    assert asked == [] and report.stopped


@pytest.mark.parametrize("hour, minute", [(8, 0), (15, 46), (16, 29)])
def test_a_fetch_does_not_start_in_the_hosts_quiet_hours(xbrl_store, tmp_path, hour, minute):
    nse, asked = fake_nse(tmp_path, {})
    files = fetching.wanted(xbrl_store, tmp_path / "fresh", ["NAZARA"])
    report = fetching.fetch(xbrl_store, tmp_path / "fresh", files, nse, cli=nse.cli,
                            clock=lambda: datetime(2026, 12, 29, hour, minute, tzinfo=IST))
    assert asked == [] and report.exit_code == fetching.EXIT_MARKET_HOURS


def test_a_fetch_runs_after_1630_and_at_weekends(xbrl_store, tmp_path):
    for when in (datetime(2026, 12, 29, 16, 30, tzinfo=IST), datetime(2027, 1, 2, 11, 0, tzinfo=IST)):
        nse, asked = fake_nse(tmp_path, {})
        empty = tmp_path / f"fresh-{when.day}"
        report = fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30"),
                                nse, cli=nse.cli, clock=lambda: when)
        assert asked and report.exit_code == fetching.EXIT_OK
