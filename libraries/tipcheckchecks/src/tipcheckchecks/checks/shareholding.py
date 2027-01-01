"""Card 3, shareholding and pledges, live for the company the user picks.

1. **Fetch.** The company's shareholding XBRL files that the store lists and this computer does not
   hold yet, from the last quarter of 2017 on, are asked for through `tipcheckxbrl.fetch` and so
   through nsefilings: NSE's public archive only, its pacing, the host's quiet hours (08:00-16:30
   IST on a weekday) and its stop at NSE's first refusal. Every filing is fetched, the ones between
   quarter ends too: they carry the share count a valuation is struck on (`docs/store.md`,
   `share_count_from_shp/1`). The answers are from 2018 (Phase 1 call 5); the quarter before is
   fetched because the first 2018 quarter is compared with it.
2. **Read.** Each file on this computer is read with step 6's read, `tipcheckrecompute.shp` (v5's
   parse, the one behind the rows the seed loaded). A filing the seed could only record as not read
   (the study had no file, or could not parse it) gets its row filled from the file, share count and
   date included, where `tipcheckxbrl.shares` reads them; a row the seed read is never changed, and
   where its file says otherwise the run says so.
3. **Step 6**, the v5 pledge method: `tipcheckrecompute.pledges.company_answers`, for every
   quarter-end filing from 2018, each answer naming the file it was read from. Saved through
   `save_run` as the app's: `origin = app`, version `VERSION`, one `check_run`.

A quarter whose file is not on this computer yet (not fetched, the fetch failed or was refused, or
NSE's archive answered 404), or could not be read, is not written, and the run is `partial` with the
count and why; step 6 leaves out a filing that has no XBRL file at all in the same way, and so is a
quarter end the store lists no filing for at all, from the company's first since 2018 to the latest
the store holds for any company (`unlisted_quarters`).

Nothing here computes a figure of its own: the read and step 6 are that library's, unchanged.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path

from tipcheckrecompute import pledges, shp
from tipcheckstore.save import RunSpec, save_run
from tipcheckxbrl import fetch as fetching

from ..runner import ORIGIN, Context, Finished

CHECK_ID = pledges.CHECK_ID
VERSION = "1.0.0"
"""The app's own version: step 6 (`recompute-v3v4/1`) over the files read here, for quarters from 2018."""
SINCE = "2018-01-01"
FETCH_SINCE = "2017-10-01"

PARAMS = json.dumps(
    {
        "since": SINCE,
        "fetch_since": FETCH_SINCE,
        "read": shp.METHOD,
        "step6": {"method": pledges.VERSION, **json.loads(pledges.PARAMS)},
    },
    sort_keys=True,
    separators=(",", ":"),
)

NOT_FETCHED = "file not fetched yet"
FETCH_FAILED = "the fetch failed; the next run asks again"
FETCH_REFUSED = "NSE refused the fetch"
NOT_IN_ARCHIVE = "not in NSE's archive (404)"
UNREADABLE = "the file could not be read"
NOT_LISTED = "no filing listed in this store (finding filings on NSE is not part of this version)"
_QUARTER_ENDS = ("03-31", "06-30", "09-30", "12-31")


def unlisted_quarters(conn: sqlite3.Connection, company_id: int) -> list[str]:
    """The quarter ends with no shareholding filing listed for the company: from its first listed
    quarter end since 2018 to the latest quarter end the store lists for any company (how far the
    harvest reached), so a gap reads as missing, not as a company with fewer quarters."""
    listed = {row[0] for row in conn.execute(
        "SELECT DISTINCT period_end FROM filing WHERE company_id = ? AND kind = 'shareholding' AND period_end >= ?",
        (company_id, SINCE),
    ) if row[0][5:] in _QUARTER_ENDS}
    last = conn.execute(
        "SELECT max(period_end) FROM filing WHERE kind = 'shareholding'"
        f" AND substr(period_end, 6) IN ({', '.join('?' for _ in _QUARTER_ENDS)})",
        _QUARTER_ENDS,
    ).fetchone()[0]
    if not listed or last is None:
        return []
    year, index = int(min(listed)[:4]), _QUARTER_ENDS.index(min(listed)[5:])
    missing = []
    while (quarter := f"{year}-{_QUARTER_ENDS[index]}") <= last:
        if quarter not in listed:
            missing.append(quarter)
        year, index = (year + 1, 0) if index == 3 else (year, index + 1)
    return missing


class Files:
    """The company's shareholding files on this computer, each read once: for every filing, the
    `source` row of the file it was read from, or why it was not read. Reading a file fills the row
    of a filing the seed could not read (`shp.fill`) and compares it with a row the seed did."""

    def __init__(self, conn: sqlite3.Connection, company_id: int, data_dir: Path, now):
        self.conn, self.data_dir, self.now = conn, data_dir, now
        self.read: dict[int, int | str] = {}
        self.filled: list[str] = []
        self.disagree: list[str] = []
        for row in conn.execute(
            "SELECT f.filing_id, f.period_end, s.source_id, s.locator, s.outcome, sh.*"
            "  FROM filing f JOIN source s USING (source_id) JOIN shareholding sh USING (filing_id)"
            " WHERE f.company_id = ? AND f.kind = 'shareholding' AND f.period_end >= ?"
            " ORDER BY f.period_end, f.filing_id",
            (company_id, FETCH_SINCE),
        ).fetchall():
            self.read[row["filing_id"]] = self._read(row)

    def file_of(self, filing_id: int) -> int | str:
        return self.read.get(filing_id, NOT_FETCHED)

    def _read(self, row: sqlite3.Row) -> int | str:
        if row["outcome"] != "content":
            return "no XBRL file"  # step 6 counts it under its own category first
        path = self.data_dir / row["locator"]
        if not path.is_file():
            last = self.conn.execute(
                "SELECT outcome FROM source WHERE kind = ? AND locator = ? AND outcome <> 'content'"
                " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
                (fetching.SHP_SOURCE_KIND, row["locator"]),
            ).fetchone()
            outcome = last["outcome"] if last is not None else None
            return {"absent": NOT_IN_ARCHIVE, "failed": FETCH_FAILED, "refused": FETCH_REFUSED}.get(outcome, NOT_FETCHED)
        source_id = self._source_for(row, hashlib.sha256(path.read_bytes()).hexdigest())
        try:
            read = shp.read_shp(path)
        except shp.NotShp:
            return UNREADABLE
        if row["enc_status"] in shp.UNREAD:
            if shp.fill(self.conn, row["filing_id"], read):
                self.filled.append(row["period_end"])
        else:
            differs = shp.disagreements(row, read)
            if differs:
                self.disagree.append(f"{row['period_end']} ({'; '.join(differs)})")
        return source_id

    def _source_for(self, row: sqlite3.Row, sha256: str) -> int:
        """The `source` row of these bytes: the fetch's own, else one recorded now."""
        found = self.conn.execute(
            "SELECT source_id FROM source WHERE kind = ? AND locator = ? AND sha256 = ?"
            " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
            (fetching.SHP_SOURCE_KIND, row["locator"], sha256),
        ).fetchone()
        if found is not None:
            return int(found["source_id"])
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO source (kind, locator, sha256, published_at, fetched_at, outcome, detail)"
                " SELECT kind, locator, ?, published_at, ?, 'content', ? FROM source WHERE source_id = ?",
                (sha256, self.now(), "found in the data folder; not fetched by this check", row["source_id"]),
            )
        return int(cur.lastrowid)


def _reason(left_out: Counter[str], disagree: list[str]) -> str | None:
    parts = []
    if left_out:
        parts.append(f"{sum(left_out.values())} quarters not answered: "
                     + "; ".join(f"{n} {why}" for why, n in sorted(left_out.items())))
    if disagree:
        parts.append(f"{len(disagree)} filings differ from their file, and the store's rows stand: "
                     f"{', '.join(disagree)}")
    return "; ".join(parts) or None


class Shareholding:
    check_id = CHECK_ID
    version = VERSION
    title = pledges.TITLE
    card_order = pledges.CARD_ORDER
    params = PARAMS

    def run(self, ctx: Context) -> Finished:
        conn = ctx.conn
        listed = conn.execute(
            "SELECT count(*) FROM filing WHERE company_id = ? AND kind = 'shareholding' AND period_end >= ?",
            (ctx.company_id, SINCE),
        ).fetchone()[0]
        if not listed:
            return Finished(
                "cant_run",
                "No shareholding filing since 2018 is listed for this company in this store, so there "
                "is nothing to fetch or read.",
                "no shareholding filing since 2018 is listed for this company; finding a company's "
                "filings on NSE is not part of this version",
            )

        started = ctx.now()
        fetched, refused = self._fetch(ctx)

        ctx.say("Reading the shareholding filings on this computer")
        files = Files(conn, ctx.company_id, ctx.data_dir, ctx.now)
        ctx.say("Working out promoter holding and pledges for each quarter (step 6)")
        found = pledges.company_answers(conn, ctx.company_id, since=SINCE, file_of=files.file_of)
        answers, left_out = found if found is not None else ([], Counter())
        if not answers and not left_out:
            return Finished(
                "cant_run",
                "None of this company's shareholding filings since 2018 is for a quarter's end, so "
                "there is no quarter to read.",
                "no quarter-end shareholding filing since 2018",
            )
        unlisted = unlisted_quarters(conn, ctx.company_id)
        if unlisted:
            left_out[NOT_LISTED] += len(unlisted)
        status = "partial" if left_out else "done"
        if not answers:
            status = "cant_run"
        reason = _reason(left_out, files.disagree)
        outcome = save_run(conn, RunSpec(
            company_id=ctx.company_id, check_id=CHECK_ID, version=VERSION, origin=ORIGIN,
            started_at=started, status=status, reason=reason, finished_at=ctx.now(), params=PARAMS,
        ), answers)
        skipped = sum(left_out.values())
        said = [f"{len(answers)} of {len(answers) + skipped} quarter ends since 2018 read."]
        if outcome.run_id is None:
            said.append("Nothing new since the last run.")
        if skipped:  # which, and why, is the run's reason: said once, not twice
            said.append(f"{skipped} were not.")
        if files.filled:
            said.append(f"{len(files.filled)} filings the studies could not read were read from their files.")
        if files.disagree:
            said.append(f"{len(files.disagree)} filings differ from their file; the store's rows stand.")
        if fetched:
            said.append(fetched)
        return Finished(status, " ".join(said), reason, outcome, nse_refused=refused)

    def _fetch(self, ctx: Context) -> tuple[str | None, str | None]:
        """Ask NSE for what is missing: the words for the screen, and NSE's refusal if it met one."""
        files = fetching.wanted_shareholding(ctx.conn, ctx.data_dir, ctx.symbols(), since=FETCH_SINCE)
        if not files:
            return None, None
        if ctx.nse is None:
            return (f"{len(files)} filings are not on this computer and were not fetched: "
                    f"{ctx.nse_missing or 'NSE is not asked from here'}."), None
        ctx.say(f"Fetching {len(files)} shareholding filings from NSE's archive, one every 1.5 s or more")
        done = [0]

        def log(line: str) -> None:
            done[0] += 0 if line.startswith("STOP") else 1
            ctx.say(f"Fetching shareholding filings from NSE's archive: {done[0]} of {len(files)}")

        fetch = fetching.fetch(ctx.conn, ctx.data_dir, files, ctx.nse, cli=ctx.nse_cli,
                               now=ctx.now, clock=ctx.clock, log=log)
        if fetch.refused:
            ctx.nse_refused = fetch.refused  # kept even if the read or step 6 raises after this
            return (f"NSE refused a request, so the fetch stopped there, as it always does at the "
                    f"first refusal ({fetch.refused}); {len(fetch.fetched)} of {len(files)} were fetched."), fetch.refused
        if fetch.stopped:
            return (f"{len(files) - len(fetch.fetched)} filings were not fetched: {fetch.stopped}. "
                    "What is already on this computer was read."), None
        words = [f"{len(fetch.fetched)} of {len(files)} filings fetched from NSE."]
        if fetch.absent:
            words.append(f"{len(fetch.absent)} are not in NSE's archive (404).")
        if fetch.failed:
            words.append(f"{len(fetch.failed)} could not be fetched this time; the next run asks again.")
        return " ".join(words), None


CHECK = Shareholding()
