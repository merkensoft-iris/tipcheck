"""Keeping each session's file raw, and its bars in the store.

A date's raw files are `raw/nse/bhavcopy/<date>.csv` and, when NSE later served different bytes for
it, `<date>.corrected-<fetch time>.csv` beside it. No raw file is ever rewritten. The bars follow
the newest one. The raw file is on disk before its rows are committed, so a run that dies between
the two is finished from the disk by the next one, without asking NSE again.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

from .fetch import Answer, Client
from .parse import FIRST_DATE, BadFile, ParsedFile, parse_csv

KIND = VENDOR = "nse_bhavcopy"
FOLDER = "nse/bhavcopy"
IST = timezone(timedelta(hours=5, minutes=30))
SETTLED_DAYS = 7
"""A file still absent this long after its date is taken as a day with no session."""


@dataclass(frozen=True)
class DayOutcome:
    day: date
    outcome: str  # content | held | unchanged | absent | failed | refused
    detail: str
    bars: int = 0
    skipped: Counter[str] = field(default_factory=Counter)
    unreadable: tuple[str, ...] = ()
    stops_run: bool = False


def now_ist() -> datetime:
    return datetime.now(IST)


def load_range(
    conn: sqlite3.Connection,
    data_dir: Path,
    first: date,
    last: date,
    client: Client,
    *,
    refetch: bool = False,
    now: Callable[[], datetime] = now_ist,
) -> Iterator[DayOutcome]:
    """Bring every date from `first` to `last` into the store, yielding what happened to each.

    Every calendar date is asked for, weekends too: NSE does hold sessions on some, and only NSE
    knows which. The run ends early when NSE refuses, or does not answer.
    """
    if first > last:
        raise ValueError(f"the from date {first} is after the to date {last}")
    if first < FIRST_DATE:
        raise ValueError(
            f"{first} is before {FIRST_DATE}, when NSE retired its older bhavcopy layout; the fetch "
            "asks only for the current one. Files already held are loaded with tipcheck-market"
        )
    if last > now().date():
        raise ValueError(f"{last} has not happened yet")
    return _load_range(conn, Path(data_dir), first, last, client, refetch, now)


def _load_range(conn, data_dir, first, last, client, refetch, now) -> Iterator[DayOutcome]:
    day = first
    while day <= last:
        outcome = _load_day(conn, data_dir, day, client, refetch, now)
        yield outcome
        if outcome.stops_run:
            return
        day += timedelta(days=1)


def _load_day(conn, data_dir: Path, day: date, client, refetch: bool, now) -> DayOutcome:
    done = _finish_from_disk(conn, data_dir, day, now)
    if done is not None and (done.outcome == "failed" or not refetch):
        return done
    if not refetch and _settled_absent(conn, day):
        return DayOutcome(day, "absent", "NSE had no file well after the date; not asked again")

    answer: Answer = client.fetch(day)
    at = now()
    if answer.outcome != "content":
        _note(conn, day, answer.outcome, answer.detail, at)
        stops = answer.outcome in ("refused", "failed")
        return DayOutcome(day, answer.outcome, answer.detail, stops_run=stops)

    sha = hashlib.sha256(answer.csv).hexdigest()
    if sha == _held_sha(conn, day):
        return DayOutcome(day, "unchanged", "the same file as the one held")
    try:
        parsed = parse_csv(answer.csv, day)
    except BadFile as error:
        detail = f"{error} ({answer.detail})"
        _note(conn, day, "failed", detail, at, sha)
        return DayOutcome(day, "failed", detail)
    path = _write_raw(data_dir, day, answer.csv, at)
    return _store(conn, day, path, sha, parsed, at, at, answer.detail)


# The raw files -------------------------------------------------------------


def _raw_files(data_dir: Path, day: date) -> list[Path]:
    """The date's raw files, oldest first."""
    folder = data_dir / "raw" / FOLDER
    original = folder / f"{day}.csv"
    corrected = sorted(folder.glob(f"{day}.corrected-*.csv"))
    return ([original] if original.exists() else []) + corrected


def _write_raw(data_dir: Path, day: date, data: bytes, at: datetime) -> Path:
    folder = data_dir / "raw" / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}.csv"
    if path.exists():
        path = folder / f"{day}.corrected-{at:%Y%m%dT%H%M%S}.csv"
        if path.exists():
            raise FileExistsError(f"{path} is already there, and a raw file is never rewritten")
    part = folder / f".{path.name}.part"
    with open(part, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(part, path)
    return path


def _locator(path: Path) -> str:
    return f"{FOLDER}/{path.name}"


def _finish_from_disk(conn, data_dir: Path, day: date, now) -> DayOutcome | None:
    """Load any raw file of the date the store does not have yet. None if the date is not held."""
    done = None
    for path in _raw_files(data_dir, day):
        if _content_sha(conn, _locator(path)) is not None:
            continue
        data = path.read_bytes()
        try:
            parsed = parse_csv(data, day)
        except BadFile as error:
            return DayOutcome(day, "failed", f"the raw file {path.name} on disk: {error}")
        written = datetime.fromtimestamp(path.stat().st_mtime, IST)
        sha = hashlib.sha256(data).hexdigest()
        done = _store(conn, day, path, sha, parsed, written, now(), "the raw file already on disk")
    if done is None and _held_sha(conn, day) is not None:
        done = DayOutcome(day, "held", "already in the store")
    return done


# The store -----------------------------------------------------------------


def _content_sha(conn, locator: str) -> str | None:
    row = conn.execute(
        "SELECT sha256 FROM source WHERE kind = ? AND locator = ? AND outcome = 'content'",
        (KIND, locator),
    ).fetchone()
    return row and row["sha256"]


def _held_sha(conn, day: date) -> str | None:
    """The sha256 of the file the date's bars follow."""
    row = conn.execute(
        "SELECT sha256 FROM source WHERE kind = ? AND outcome = 'content'"
        " AND (locator = ? OR locator GLOB ?) ORDER BY source_id DESC LIMIT 1",
        (KIND, f"{FOLDER}/{day}.csv", f"{FOLDER}/{day}.corrected-*.csv"),
    ).fetchone()
    return row and row["sha256"]


def _settled_absent(conn, day: date) -> bool:
    row = _last_note(conn, day)
    return row is not None and row["outcome"] == "absent" and _is_settled(day, row["fetched_at"])


def _is_settled(day: date, asked_at: str) -> bool:
    return datetime.fromisoformat(asked_at).date() >= day + timedelta(days=SETTLED_DAYS)


def _last_note(conn, day: date):
    return conn.execute(
        "SELECT outcome, sha256, fetched_at FROM source WHERE kind = ? AND locator = ?"
        " ORDER BY source_id DESC LIMIT 1",
        (KIND, f"{FOLDER}/{day}.csv"),
    ).fetchone()


def _note(conn, day: date, outcome: str, detail: str, at: datetime, sha: str | None = None) -> None:
    """Record an answer that is not data, unless it only repeats the last one for the date."""
    asked_at = at.isoformat(timespec="seconds")
    last = _last_note(conn, day)
    if last is not None and last["outcome"] == outcome and last["sha256"] == sha:
        if outcome == "failed" and sha is not None:
            return  # the same wrong file again
        if outcome == "absent" and (
            _is_settled(day, last["fetched_at"]) or not _is_settled(day, asked_at)
        ):
            return
    with conn:
        _add_source(conn, f"{FOLDER}/{day}.csv", sha, asked_at, outcome, detail)


def _add_source(conn, locator, sha, fetched_at, outcome, detail) -> int:
    cur = conn.execute(
        "INSERT INTO source (kind, locator, sha256, fetched_at, outcome, detail)"
        " VALUES (?,?,?,?,?,?)",
        (KIND, locator, sha, fetched_at, outcome, detail),
    )
    return int(cur.lastrowid)


def _store(
    conn, day: date, path: Path, sha: str, parsed: ParsedFile, fetched: datetime, at: datetime,
    origin: str,
) -> DayOutcome:  # fmt: skip
    """One file's `source` row and its bars, in one transaction."""
    with conn:
        source_id = _add_source(
            conn, _locator(path), sha, fetched.isoformat(timespec="seconds"), "content",
            f"{_summary(parsed)}; {origin}",
        )  # fmt: skip
        _write_bars(conn, day, parsed, source_id, at.isoformat(timespec="seconds"))
    return DayOutcome(
        day, "content", _summary(parsed), len(parsed.bars), parsed.skipped, tuple(parsed.unreadable)
    )


def _summary(parsed: ParsedFile) -> str:
    words = f"{len(parsed.bars)} bars from {parsed.rows} rows"
    if parsed.skipped:
        words += "; left out: " + ", ".join(f"{n} {why}" for why, n in parsed.skipped.most_common())
    if parsed.unreadable:
        words += " (" + "; ".join(parsed.unreadable[:5])
        more = len(parsed.unreadable) - 5
        words += f"; and {more} more)" if more > 0 else ")"
    return words


def _write_bars(conn, day: date, parsed: ParsedFile, source_id: int, at: str) -> None:
    """Make the date's bars exactly this file's: add, change and remove what differs."""
    session = day.isoformat()
    series = {
        row["instrument_key"]: row["series_id"]
        for row in conn.execute(
            "SELECT series_id, instrument_key FROM price_series"
            " WHERE vendor = ? AND superseded_by IS NULL",
            (VENDOR,),
        )
    }
    held = {
        row["series_id"]: tuple(row)[1:]
        for row in conn.execute(
            "SELECT b.series_id, b.open, b.high, b.low, b.close, b.volume"
            " FROM price_series s JOIN price_bar b USING (series_id)"
            " WHERE s.vendor = ? AND s.superseded_by IS NULL AND b.session_date = ?",
            (VENDOR, session),
        )
    }
    changed = []
    for bar in parsed.bars.values():
        key = f"NSE_EQ|{bar.isin}"
        if key not in series:
            series[key] = conn.execute(
                "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
                " VALUES (?, ?, 'raw', ?)",
                (key, VENDOR, at),
            ).lastrowid
        values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
        if held.pop(series[key], None) != values:
            changed.append((series[key], session, *values))
    conn.executemany("INSERT OR REPLACE INTO price_bar VALUES (?,?,?,?,?,?,?)", changed)
    # What is left in `held` was in the file this one corrects and is not in this one.
    conn.executemany(
        "DELETE FROM price_bar WHERE series_id = ? AND session_date = ?",
        [(series_id, session) for series_id in held],
    )
    # `fetched_at` is what tells a check its prices changed (tipcheckstore's inputs digest).
    conn.executemany(
        "UPDATE price_series SET source_id = ?, fetched_at = ?,"
        " first_date = (SELECT min(session_date) FROM price_bar b"
        "               WHERE b.series_id = price_series.series_id),"
        " last_date = (SELECT max(session_date) FROM price_bar b"
        "              WHERE b.series_id = price_series.series_id)"
        " WHERE series_id = ?",
        [(source_id, at, series_id) for series_id in [row[0] for row in changed] + list(held)],
    )
