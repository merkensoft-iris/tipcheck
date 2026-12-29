"""The re-fetch: what it asks for, what it records, and that a refusal stops it.

nsefilings is not in this repository, so these tests hand the fetch a stand-in with nsefilings'
shape — its `client` (Got, NotFound, Failed, Refused, MarketHours, archive_url_ok, state_dir) and
its `harvest.download` — that answers from the fixture files and never opens a connection.
"""

from __future__ import annotations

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


def fake_nse(tmp_path: Path, answers: dict[str, object]):
    """A stand-in nsefilings: `answers` maps a file name to what NSE says (default: the file)."""
    asked: list[str] = []

    def download(cli, url, path):
        name = url.rsplit("/", 1)[-1]
        asked.append(name)
        answer = answers.get(name, "file")
        if isinstance(answer, Exception):
            raise answer
        if answer == "file":
            found = list(FIXTURES.rglob(name))
            if not found:
                return Failed("not among the fixtures")
            body = found[0].read_bytes()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            return Got(body)
        return answer

    client = SimpleNamespace(
        Got=Got, NotFound=NotFound, Failed=Failed, Refused=Refused, MarketHours=MarketHours,
        ARCHIVE_PREFIX=PREFIX, archive_url_ok=lambda url: url.startswith(PREFIX),
        state_dir=lambda: tmp_path / "nsefilings-state",
    )
    return SimpleNamespace(client=client, harvest=SimpleNamespace(download=download)), asked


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
    report = fetching.fetch(xbrl_store, empty, files, nse, cli=object(), clock=evening, now=lambda: "2026-12-29T22:00:00+05:30")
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
    report = fetching.fetch(xbrl_store, data_dir, fetching.wanted(xbrl_store, data_dir, ["NAZARA"]), nse, cli=object(), clock=evening)
    assert report.absent == [locator(NAZARA, "INDAS_112296_1226476_14082024062039.xml")]
    assert "404" in _sources(xbrl_store, "absent")[0]["detail"]
    assert fetching.wanted(xbrl_store, data_dir, ["NAZARA"]) == []

    empty = tmp_path / "fresh"
    nse, _ = fake_nse(tmp_path, {"INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml": Failed("rc=28 http=0")})
    report = fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30"), nse, cli=object(), clock=evening)
    assert report.exit_code == fetching.EXIT_TRANSIENT
    assert len(fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30")) == 1


def test_the_first_refusal_stops_the_fetch_and_writes_nothing(xbrl_store, tmp_path):
    empty = tmp_path / "fresh"
    first = "INDAS_116761_1315191_15112024045205.xml"
    nse, asked = fake_nse(tmp_path, {first: Refused("http 403")})
    files = fetching.wanted(xbrl_store, empty, ["NAZARA"])
    report = fetching.fetch(xbrl_store, empty, files, nse, cli=object(), clock=evening)
    assert report.exit_code == fetching.EXIT_REFUSED
    assert asked == ["INDAS_112296_1226476_14082024062039.xml", first]   # nothing after the refusal
    assert len(_sources(xbrl_store, "refused")) == 1
    assert not (empty / locator(NAZARA, first)).exists()


def test_market_hours_stop_the_fetch(xbrl_store, tmp_path):
    nse, asked = fake_nse(tmp_path, {"INDAS_112296_1226476_14082024062039.xml": MarketHours("08:00-15:45 IST")})
    report = fetching.fetch(xbrl_store, tmp_path / "fresh", fetching.wanted(xbrl_store, tmp_path / "fresh", ["NAZARA"]), nse, cli=object(), clock=evening)
    assert report.exit_code == fetching.EXIT_MARKET_HOURS
    assert len(asked) == 1


def test_a_link_outside_nses_archive_is_never_requested(xbrl_store, data_dir, tmp_path):
    with xbrl_store:
        xbrl_store.execute("UPDATE source SET detail = 'https://example.com/x.xml'"
                      " WHERE locator = ?", (locator(NAZARA, "INDAS_112296_1226476_14082024062039.xml"),))
    nse, asked = fake_nse(tmp_path, {})
    report = fetching.fetch(xbrl_store, data_dir, fetching.wanted(xbrl_store, data_dir, ["NAZARA"]), nse, cli=object(), clock=evening)
    assert asked == []
    assert report.failed and report.asked == 0


def test_another_nsefilings_run_holding_the_lock_stops_this_one(xbrl_store, data_dir, tmp_path):
    import fcntl
    nse, asked = fake_nse(tmp_path, {})
    lock_path = tmp_path / "nsefilings-state" / "run.lock"
    lock_path.parent.mkdir(parents=True)
    with open(lock_path, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        report = fetching.fetch(xbrl_store, data_dir, fetching.wanted(xbrl_store, data_dir, ["NAZARA"]), nse, cli=object(), clock=evening)
    assert asked == [] and report.stopped


@pytest.mark.parametrize("hour, minute", [(8, 0), (15, 46), (16, 29)])
def test_a_fetch_does_not_start_in_the_hosts_quiet_hours(xbrl_store, tmp_path, hour, minute):
    nse, asked = fake_nse(tmp_path, {})
    files = fetching.wanted(xbrl_store, tmp_path / "fresh", ["NAZARA"])
    report = fetching.fetch(xbrl_store, tmp_path / "fresh", files, nse, cli=object(),
                            clock=lambda: datetime(2026, 12, 29, hour, minute, tzinfo=IST))
    assert asked == [] and report.exit_code == fetching.EXIT_MARKET_HOURS


def test_a_fetch_runs_after_1630_and_at_weekends(xbrl_store, tmp_path):
    for when in (datetime(2026, 12, 29, 16, 30, tzinfo=IST), datetime(2027, 1, 2, 11, 0, tzinfo=IST)):
        nse, asked = fake_nse(tmp_path, {})
        empty = tmp_path / f"fresh-{when.day}"
        report = fetching.fetch(xbrl_store, empty, fetching.wanted(xbrl_store, empty, ["NAZARA"], since="2025-09-30"),
                                nse, cli=object(), clock=lambda: when)
        assert asked and report.exit_code == fetching.EXIT_OK
