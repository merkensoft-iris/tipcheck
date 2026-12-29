"""Re-fetch the results XBRL files the store lists, through `nsefilings`, into the data folder.

The store already knows every file: the seed loaded the harvest's `manifest.csv` as one `source`
row per filing, its locator the file's place under the data folder
(`raw/nse/results-xbrl/<SYMBOL>/<file>.xml`) and its detail the NSE URL it was listed at. This
module asks NSE for the ones not yet on disk, one at a time, and writes each answer where the run
will read it.

It does not talk to NSE itself. `nsefilings` (trader-essence's `libraries/nsefilings`, given on the
command line because it lives in another repository) is the one tool the captain allowed NSE's
`/api/` for, and every term of that exception is its client's: GET only, at most one request per
1.5 s **host-wide**, only files under `https://nsearchives.nseindia.in/corporate/xbrl/`, the
market-hours stop asked before every request — widened here to this host's quiet hours, 08:00-16:30
IST on a weekday, so a fetch neither starts nor carries on then — and **the first
refusal (401/403/429, or a block page where XBRL was expected) stops the run** — no back-off, no
retry, nothing written. This module holds nsefilings' host-wide run lock for the length of the
fetch, as its own harvest does, so the two never run at once.

Every answer is a `source` row (a failed fetch is a row, never silence, `docs/store.md`):

| NSE answered | `source.outcome` | On disk |
|---|---|---|
| the file | `content`, with its sha256 | `raw/nse/results-xbrl/<SYMBOL>/<file>.xml` |
| 404 | `absent` | nothing |
| a transient failure | `failed`, with the reason | nothing; the next run asks again |
| a refusal | `refused`, and the fetch **stops** | nothing |

The full fetch (13,734 files) is not something this module decides to do: it fetches what it is
asked for, and asking for every company takes `--all`.
"""

from __future__ import annotations

import fcntl
import hashlib
import importlib
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Sequence

from .run import IST, SOURCE_KIND, in_quiet_hours, now_ist

EXIT_OK, EXIT_TRANSIENT, EXIT_MARKET_HOURS, EXIT_REFUSED, EXIT_LOCKED = 0, 2, 3, 4, 5


@dataclass(frozen=True)
class Wanted:
    """One file the store lists and the data folder does not hold."""

    source_id: int
    symbol: str
    locator: str
    url: str
    published_at: str | None


@dataclass
class FetchReport:
    asked: int = 0
    fetched: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    refused: str | None = None
    stopped: str | None = None

    @property
    def exit_code(self) -> int:
        if self.refused:
            return EXIT_REFUSED
        if self.stopped:
            return EXIT_MARKET_HOURS
        return EXIT_TRANSIENT if self.failed else EXIT_OK


def load_nsefilings(src: str | Path) -> SimpleNamespace:
    """nsefilings' client and harvest modules, from a checkout's `libraries/nsefilings/src`."""
    src = str(Path(src).resolve())
    if src not in sys.path:
        sys.path.insert(0, src)
    client = importlib.import_module("nsefilings.client")
    harvest = importlib.import_module("nsefilings.harvest")
    return SimpleNamespace(client=client, harvest=harvest)


def wanted(
    conn: sqlite3.Connection,
    data_dir: str | Path,
    symbols: Sequence[str] | None,
    *,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[Wanted]:
    """The listed files not yet on disk, for `symbols` (None: every company), oldest first.

    A file whose last fetch answered 404 is not asked for again; a transient failure is.
    """
    data_dir = Path(data_dir)
    rows = conn.execute(
        "SELECT s.source_id, a.value AS symbol, s.locator, s.detail AS url, s.published_at, f.period_end"
        "  FROM filing f JOIN source s USING (source_id)"
        "  JOIN company_alias a ON a.company_id = f.company_id AND a.kind = 'nse_symbol'"
        "   AND s.locator LIKE 'raw/nse/results-xbrl/' || a.value || '/%'"
        " WHERE f.kind = 'results' AND s.kind = ? AND s.outcome = 'content'"
        " ORDER BY a.value, f.period_end, s.locator",
        (SOURCE_KIND,),
    ).fetchall()
    keep = {s.upper() for s in symbols} if symbols is not None else None
    out: list[Wanted] = []
    for r in rows:
        if keep is not None and r["symbol"].upper() not in keep:
            continue
        if (since and r["period_end"] < since) or (until and r["period_end"] > until):
            continue
        if (data_dir / r["locator"]).is_file() or _known_absent(conn, r["locator"]):
            continue
        out.append(Wanted(r["source_id"], r["symbol"], r["locator"], r["url"] or "", r["published_at"]))
        if limit is not None and len(out) >= limit:
            break
    return out


def _known_absent(conn: sqlite3.Connection, locator: str) -> bool:
    row = conn.execute(
        "SELECT outcome FROM source WHERE kind = ? AND locator = ? AND outcome <> 'content'"
        " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
        (SOURCE_KIND, locator),
    ).fetchone()
    return row is not None and row["outcome"] == "absent"


def fetch(
    conn: sqlite3.Connection,
    data_dir: str | Path,
    files: Sequence[Wanted],
    nse: SimpleNamespace,
    *,
    cli=None,
    now: Callable[[], str] = now_ist,
    clock: Callable[[], datetime] = lambda: datetime.now(IST),
    log: Callable[[str], None] = lambda message: None,
) -> FetchReport:
    """Fetch `files` with nsefilings' client, recording every answer; stop at the first refusal."""
    data_dir = Path(data_dir)
    report = FetchReport()
    if in_quiet_hours(clock()):
        report.stopped = "08:00-16:30 IST on a weekday: no heavy job on this host"
        return report
    if cli is None:
        cli = nse.client.Client(nse.client.CurlTransport(),
                                guard=lambda: nse.harvest.in_market_hours(clock()) or in_quiet_hours(clock()))
    lock_path = nse.client.state_dir() / "run.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            report.stopped = f"another nsefilings run on this host holds {lock_path}"
            return report
        try:
            _fetch_all(conn, data_dir, files, nse, cli, now, log, report)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    return report


def _fetch_all(conn, data_dir: Path, files, nse, cli, now, log, report: FetchReport) -> None:
    for want in files:
        if not nse.client.archive_url_ok(want.url):
            # nsefilings never requests a link outside the archive's XBRL directory; nor does this.
            _record(conn, want, now(), "failed", None, f"not requested: {want.url[:160]} is outside "
                    f"{nse.client.ARCHIVE_PREFIX}")
            report.failed.append((want.locator, "link outside the archive"))
            continue
        path = data_dir / want.locator
        report.asked += 1
        try:
            result = nse.harvest.download(cli, want.url, path)
        except nse.client.Refused as exc:
            _record(conn, want, now(), "refused", None, f"NSE refused: {exc}")
            report.refused = str(exc)
            log(f"STOP: NSE refused {want.locator}: {exc}")
            return
        except nse.client.MarketHours as exc:
            report.stopped = str(exc)
            log(f"STOP: {exc}")
            return
        if isinstance(result, nse.client.Got):
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            _record(conn, want, now(), "content", sha, want.url)
            report.fetched.append(want.locator)
            log(f"fetched {want.locator}")
        elif isinstance(result, nse.client.NotFound):
            _record(conn, want, now(), "absent", None, f"404 from NSE's archive: {want.url}")
            report.absent.append(want.locator)
            log(f"404 {want.locator}")
        else:
            _record(conn, want, now(), "failed", None, f"{result.reason}: {want.url}")
            report.failed.append((want.locator, result.reason))
            log(f"failed {want.locator}: {result.reason}")


def _record(conn: sqlite3.Connection, want: Wanted, at: str, outcome: str, sha: str | None, detail: str) -> None:
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO source (kind, locator, sha256, published_at, fetched_at, outcome, detail)"
            " VALUES (?,?,?,?,?,?,?)",
            (SOURCE_KIND, want.locator, sha, want.published_at, at, outcome, detail),
        )
