"""Re-fetch the results XBRL files the store lists, through `nsefilings`, into the data folder.

The store already knows every file: the seed loaded the harvest's `manifest.csv` as one `source`
row per filing, its locator the file's place under the data folder
(`raw/nse/results-xbrl/<SYMBOL>/<file>.xml`) and its detail the NSE URL it was listed at. This
module asks NSE for the ones not yet on disk, one at a time, and writes each answer where the run
will read it.

It asks **NSE's public archive only**, never its `/api/`: the captain allowed `/api/` for
nsefilings' own quarterly run and nothing else, so nsefilings' `harvest.download`, which tries the
download API first, is not used. Each request goes through nsefilings' client (trader-essence's
`libraries/nsefilings`, given on the command line because it lives in another repository), so every
term of its pacing is kept: GET only, at most one request per 1.5 s **host-wide**, only files under
`https://nsearchives.nseindia.in/corporate/xbrl/`, the market-hours stop asked before every
request — widened here to this host's quiet hours, 08:00-16:30 IST on a weekday, so a fetch neither
starts nor carries on then — and **the first refusal (401/403/429, or a 200 answer that is not
XBRL: NSE's block page) stops the run** — no back-off, no retry, nothing written. A file is written
through a `.part` file, so a half-written one is never read. This module holds nsefilings' host-wide
run lock for the length of the fetch, as its own harvest does, so the two never run at once.

Every answer is a `source` row (a failed fetch is a row, never silence, `docs/store.md`):

| NSE answered | `source.outcome` | On disk |
|---|---|---|
| the file | `content`, with its sha256 | `raw/nse/results-xbrl/<SYMBOL>/<file>.xml` |
| 404 | `absent` | nothing |
| a transient failure | `failed`, with the reason | nothing; the next run asks again |
| a refusal | `refused`, and the fetch **stops** (even when that row cannot be written) | nothing |

The company's shareholding XBRL files come the same way (`wanted_shareholding`), from the same
archive directory, and land at `raw/nse/shp-xbrl/<SYMBOL>/<file>.xml`, each answer a `source` row of
kind `nse_shp_xbrl`. The seed kept their file names but not their URLs (the source row's detail is
the filing's taxonomy), so the URL is the archive's XBRL directory and the file name, as the
harvest's `shareholding.csv` listed every one of them.

The full fetch (13,734 files) is not something this module decides to do: it fetches what it is
asked for, and asking for every company takes `--all`.
"""

from __future__ import annotations

import fcntl
import hashlib
import importlib
import os
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Sequence

from .run import IST, SOURCE_KIND, in_quiet_hours, now_ist

EXIT_OK, EXIT_TRANSIENT, EXIT_MARKET_HOURS, EXIT_REFUSED, EXIT_LOCKED = 0, 2, 3, 4, 5
SHP_SOURCE_KIND = "nse_shp_xbrl"
ARCHIVE = "https://nsearchives.nseindia.in/corporate/xbrl/"
"""NSE's public archive's XBRL directory (nsefilings' `ARCHIVE_PREFIX`), where the harvest listed every
shareholding file. `archive_url_ok` is still asked before each request."""


@dataclass(frozen=True)
class Wanted:
    """One file the store lists and the data folder does not hold."""

    source_id: int
    symbol: str
    locator: str
    url: str
    published_at: str | None
    kind: str = SOURCE_KIND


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
        if (data_dir / r["locator"]).is_file() or _known_absent(conn, r["locator"], SOURCE_KIND):
            continue
        out.append(Wanted(r["source_id"], r["symbol"], r["locator"], r["url"] or "", r["published_at"]))
        if limit is not None and len(out) >= limit:
            break
    return out


def wanted_shareholding(
    conn: sqlite3.Connection,
    data_dir: str | Path,
    symbols: Sequence[str],
    *,
    since: str | None = None,
) -> list[Wanted]:
    """The company's listed shareholding files not yet on disk, oldest first, as `wanted` finds the
    results files: a 404 is not asked for again, a transient failure is. Every filing since `since`
    is wanted, the ones between quarter ends too, since the share count is read from all of them."""
    data_dir = Path(data_dir)
    keep = {s.upper() for s in symbols}
    rows = conn.execute(
        "SELECT s.source_id, a.value AS symbol, s.locator, s.published_at, f.period_end"
        "  FROM filing f JOIN source s USING (source_id)"
        "  JOIN company_alias a ON a.company_id = f.company_id AND a.kind = 'nse_symbol'"
        "   AND s.locator LIKE 'raw/nse/shp-xbrl/' || a.value || '/%'"
        " WHERE f.kind = 'shareholding' AND s.kind = ? AND s.outcome = 'content'"
        " ORDER BY f.period_end, ifnull(f.broadcast_at, ''), s.locator",
        (SHP_SOURCE_KIND,),
    ).fetchall()
    out: list[Wanted] = []
    for r in rows:
        if r["symbol"].upper() not in keep or (since and r["period_end"] < since):
            continue
        if (data_dir / r["locator"]).is_file() or _known_absent(conn, r["locator"], SHP_SOURCE_KIND):
            continue
        url = ARCHIVE + r["locator"].rsplit("/", 1)[-1]
        out.append(Wanted(r["source_id"], r["symbol"], r["locator"], url, r["published_at"], SHP_SOURCE_KIND))
    return out


def _known_absent(conn: sqlite3.Connection, locator: str, kind: str) -> bool:
    row = conn.execute(
        "SELECT outcome FROM source WHERE kind = ? AND locator = ? AND outcome <> 'content'"
        " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
        (kind, locator),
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
            result = _download(nse, cli, want.url, path)
        except nse.client.Refused as exc:
            # The refusal stops the run whether or not its row can be written (a store locked by
            # another writer), so a caller never mistakes it for an error and asks NSE again.
            report.refused = str(exc)
            unrecorded = ""
            try:
                _record(conn, want, now(), "refused", None, f"NSE refused: {exc}")
            except sqlite3.Error as error:
                unrecorded = f" (the refusal could not be recorded: {error})"
            log(f"STOP: NSE refused {want.locator}: {exc}{unrecorded}")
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


_FIRST_ELEMENT = re.compile(rb"<(?![?!/])(?:[A-Za-z_][\w.\-]*:)?([A-Za-z_][\w.\-]*)")


def is_xbrl(body: bytes) -> bool:
    """True when the document's first element is an XBRL instance's root (`xbrl`, any prefix), as
    nsefilings tests it. NSE's block page is a 200 HTML page; a JSON error is not XBRL either."""
    m = _FIRST_ELEMENT.search(body[:8192])
    return bool(m) and m.group(1) == b"xbrl"


def _download(nse: SimpleNamespace, cli, url: str, path: Path):
    """One file from the public archive, through nsefilings' client: `Got`, `NotFound` or `Failed`.
    A 200 answer that is not XBRL is a refusal, and nothing is written. The caller checks
    `archive_url_ok(url)` first; this asks nothing else."""
    assert nse.client.archive_url_ok(url), url
    res = cli.get(url, nse.client.REF_INTEGRATED)
    if isinstance(res, nse.client.Got):
        if not is_xbrl(res.body):
            raise nse.client.Refused(url, "a 200 answer that is not XBRL (a block page?)")
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(res.body)
        os.replace(part, path)
    return res


def _record(conn: sqlite3.Connection, want: Wanted, at: str, outcome: str, sha: str | None, detail: str) -> None:
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO source (kind, locator, sha256, published_at, fetched_at, outcome, detail)"
            " VALUES (?,?,?,?,?,?,?)",
            (want.kind, want.locator, sha, want.published_at, at, outcome, detail),
        )
