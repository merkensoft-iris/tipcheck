"""NSE's public archive files that are not XBRL, fetched through nsefilings' client.

Three files, each named here exactly, and nothing else (`archive_file_ok`):

| File | What it is | Kept as |
|---|---|---|
| `content/cm/REG1_IND<DDMMYY>.csv` | NSE's surveillance file: one row per symbol with its GSM, ASM, ESM and other stages, published the evening of the session it is named for and carrying the next session's state | `raw/nse/reg1-ind/REG1_IND<DDMMYY>.csv` |
| `content/equities/EQUITY_L.csv` | the list of equities, with each company's name as NSE writes it: the announcements feed names a company, not its symbol | `raw/nse/equity-list/EQUITY_L.<date>.csv` |
| `content/RSS/Online_announcements.xml` | NSE's corporate announcements feed: its latest announcements only, not an archive of them | `raw/nse/announcements/Online_announcements.<fetched>.xml` |

Each request goes through nsefilings' client, as the results XBRL does (`tipcheckxbrl.fetch`), so
its terms are kept: GET only, one request every 1.5 s or more **host-wide**, the quiet hours
(08:00-16:30 IST on a weekday) asked before every request, nsefilings' run lock held for the length
of the fetch, and **the first refusal stops it** (401/403/429, or a 200 answer that is not the file
asked for: NSE's block page). NSE's `/api/` is never asked: none of these is under it.

Every answer is a `source` row, as the XBRL fetch records its own: `content` with its sha256 and the
file written through a `.part` file, `absent` for a 404, `failed` with the reason, `refused`.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Iterator

from tipcheckxbrl.run import in_quiet_hours

HOST = "https://nsearchives.nseindia.com"
REG1_URL = HOST + "/content/cm/REG1_IND{:%d%m%y}.csv"
EQUITY_URL = HOST + "/content/equities/EQUITY_L.csv"
ANNOUNCEMENTS_URL = HOST + "/content/RSS/Online_announcements.xml"
REFERER = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
_FILE_RE = re.compile(
    re.escape(HOST) + r"/content/(?:cm/REG1_IND\d{6}\.csv|equities/EQUITY_L\.csv|RSS/Online_announcements\.xml)"
)

REG1_KIND, EQUITY_KIND, ANNOUNCEMENTS_KIND = "nse_reg1_ind", "nse_equity_list", "nse_announcements"
QUIET = "08:00-16:30 IST on a weekday: no heavy job on this host"


def archive_file_ok(url: str) -> bool:
    """True only for the three archive files above: never NSE's `/api/`, never another path."""
    return bool(_FILE_RE.fullmatch(url or ""))


@dataclass(frozen=True)
class Want:
    """One file to ask for: where it is, where it goes, and what its first bytes must be."""

    kind: str
    url: str
    locator: str
    looks_right: Callable[[bytes], bool]


@dataclass
class Fetched:
    """What one fetch of one file came to."""

    outcome: str  # content | absent | failed | refused | not_asked
    source_id: int | None = None
    detail: str | None = None


@dataclass
class Session:
    """The fetches of one check run: whether NSE may be asked at all, and its refusal if it met one."""

    conn: sqlite3.Connection
    data_dir: Path
    nse: SimpleNamespace | None
    cli: object
    now: Callable[[], str]
    not_asked: str | None = None  # why nothing is asked, when nothing is
    refused: str | None = None
    on_refused: Callable[[str], None] | None = None
    """Told of NSE's refusal the moment it comes, before its `source` row is written, so the refusal
    is kept (`Context.nse_refused`) even when that write, or anything after it, raises."""

    def _refuse(self, why: str) -> None:
        self.refused = why
        if self.on_refused is not None:
            self.on_refused(why)

    def get(self, want: Want) -> Fetched:
        """Ask for one file, unless this session may not ask; record the answer."""
        if self.refused:
            return Fetched("not_asked", detail=f"NSE refused a request earlier ({self.refused})")
        if self.not_asked:
            return Fetched("not_asked", detail=self.not_asked)
        nse = self.nse
        assert archive_file_ok(want.url), want.url  # nothing here builds any other address
        try:
            res = self.cli.get(want.url, REFERER)
        except nse.client.Refused as exc:
            self._refuse(str(exc))
            return Fetched("refused", self._record(want, "refused", None, f"NSE refused: {exc}"), f"NSE refused: {exc}")
        except nse.client.MarketHours as exc:
            self.not_asked = str(exc)
            return Fetched("not_asked", detail=str(exc))
        if isinstance(res, nse.client.Got):
            if not want.looks_right(res.body):
                self._refuse(f"{want.url}: a 200 answer that is not the file asked for (a block page?)")
                return Fetched("refused", self._record(want, "refused", None, f"NSE refused: {self.refused}"),
                               f"NSE refused: {self.refused}")
            path = self.data_dir / want.locator
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            part.write_bytes(res.body)
            os.replace(part, path)
            sha = hashlib.sha256(res.body).hexdigest()
            return Fetched("content", self._record(want, "content", sha, want.url))
        if isinstance(res, nse.client.NotFound):
            return Fetched("absent", self._record(want, "absent", None, f"404 from NSE's archive: {want.url}"))
        return Fetched("failed", self._record(want, "failed", None, f"{res.reason}: {want.url}"), res.reason)

    def _record(self, want: Want, outcome: str, sha: str | None, detail: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO source (kind, locator, sha256, fetched_at, outcome, detail)"
                " VALUES (?,?,?,?,?,?)",
                (want.kind, want.locator, sha, self.now(), outcome, detail),
            )
            if cur.rowcount:
                return int(cur.lastrowid)
            return self.conn.execute(
                "SELECT source_id FROM source WHERE kind = ? AND locator = ? AND ifnull(sha256, '') = ?"
                " ORDER BY source_id DESC LIMIT 1",
                (want.kind, want.locator, sha or ""),
            ).fetchone()[0]


@contextmanager
def session(
    conn: sqlite3.Connection,
    data_dir: Path,
    nse: SimpleNamespace | None,
    *,
    cli=None,
    nse_missing: str | None,
    now: Callable[[], str],
    clock: Callable[[], datetime],
    on_refused: Callable[[str], None] | None = None,
) -> Iterator[Session]:
    """A fetch session holding nsefilings' run lock, or one that asks nothing and says why."""
    if nse is None:
        yield Session(conn, data_dir, None, None, now, not_asked=nse_missing or "NSE is not asked from here")
        return
    if in_quiet_hours(clock()):
        yield Session(conn, data_dir, nse, None, now, not_asked=QUIET)
        return
    if cli is None:
        cli = nse.client.Client(nse.client.CurlTransport(),
                                guard=lambda: nse.harvest.in_market_hours(clock()) or in_quiet_hours(clock()))
    lock_path = nse.client.state_dir() / "run.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield Session(conn, data_dir, nse, None, now,
                          not_asked=f"another nsefilings run on this host holds {lock_path}")
            return
        try:
            yield Session(conn, data_dir, nse, cli, now, on_refused=on_refused)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def held_source(conn: sqlite3.Connection, data_dir: Path, kind: str, locator: str) -> int | None:
    """The source row of a file this computer holds, or None when it holds none."""
    if not (data_dir / locator).is_file():
        return None
    row = conn.execute(
        "SELECT source_id FROM source WHERE kind = ? AND locator = ? AND outcome = 'content'"
        " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
        (kind, locator),
    ).fetchone()
    return row[0] if row else None
