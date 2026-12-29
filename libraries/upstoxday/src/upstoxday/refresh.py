"""Bring one instrument's day bars up to the last finished session.

Upstox adjusts its whole history after a split or a bonus, so bars pulled before one and bars
pulled after do not belong in one series. A refresh therefore asks again for the last
`OVERLAP_SESSIONS` stored sessions along with whatever is new. If they agree, the new bars are
appended. If they do not, or a split has gone ex since the last pull, the whole history is pulled
again as a new series that supersedes the old one, whose bars stay.

No transaction is open while a request is out: the store is read first, the answers are fetched
and kept on disk, and then every row is written in one transaction that first checks the series is
still the one that was read.
"""

from __future__ import annotations

import contextlib
import hashlib
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable, Iterator

from tipcheckstore import connect

from . import raw, vendor
from .instruments import check_key
from .vendor import IST, Bar, Fetch, Pacer, VendorFailure

VENDOR = "upstox"
ADJUSTMENT = "vendor_adjusted"
SOURCE_KIND = "upstox_day"

# The seed's earliest dated answer is a breakout of 12 Feb 2014 and a breakout looks back 250
# sessions, so a series starts a little before that rather than at Upstox's own 2000.
HISTORY_START = date(2013, 1, 1)

# Two trading weeks. They cost nothing (the same one request carries them), and they leave room
# for Upstox to adjust its history some days after the ex-date and still be caught.
OVERLAP_SESSIONS = 10

# Half a paisa. Prices move in whole paise, so a real change is at least twice this, while the
# same price written with another number of decimals, or read back as a float, is far inside it.
PRICE_TOLERANCE = 0.005

# A session counts as finished from 20:00 IST. The normal one is over by 16:00, but the Diwali
# (Muhurat) session has run until about 19:15, and one hour serves both.
SESSION_FINAL_AT = time(20, 0)

Now = Callable[[], datetime]


class RefreshRunning(RuntimeError):
    """This instrument is already being refreshed; nothing was asked or written."""


class RefreshFailed(RuntimeError):
    """The refresh wrote no bars. The reason is in words here and on the `source` rows it left."""

    def __init__(self, kind: str, words: str) -> None:
        super().__init__(words)
        self.kind = kind
        self.words = words


@dataclass(frozen=True)
class Outcome:
    """What a refresh did. `what` is first_pull, topped_up, repulled or nothing_new."""

    what: str
    reason: str | None  # why the history was pulled again; None otherwise
    instrument_key: str
    series_id: int
    supersedes: int | None
    first_date: str
    last_date: str
    bars: int
    bars_added: int
    added_from: str | None
    added_to: str | None
    checked_through: str  # the last finished session when the refresh started
    volume_differences: int
    requests: int


@dataclass(frozen=True)
class _Series:
    series_id: int
    first_date: str
    last_date: str
    fetched_at: str


@dataclass(frozen=True)
class _Answer:
    first: date
    last: date
    locator: str
    sha256: str
    fetched_at: str
    seen: bool  # these very bytes are already in the store as a good answer
    bars: list[Bar]


def source_locators(instrument_key: str) -> tuple[str, str]:
    """How the locators of this instrument's `source` rows begin: a kept answer's file, or, when
    nothing came back to keep, the address that was asked."""
    return (raw.folder_locator(instrument_key), vendor.instrument_url(instrument_key))


def ist_now() -> datetime:
    return datetime.now(IST)


def last_finished_session(at: datetime) -> date:
    """The latest calendar day whose session is over at `at`. Whether it traded is Upstox's to say."""
    local = at.astimezone(IST)
    return local.date() if local.time() >= SESSION_FINAL_AT else local.date() - timedelta(days=1)


def ranges(first: date, last: date) -> list[tuple[date, date]]:
    """`first`..`last` in pieces of at most a decade, newest first: the documented limit of one
    day-candle request is "1 decade leading up to the to_date"."""
    pieces = []
    while last >= first:
        try:
            decade = last.replace(year=last.year - 10)
        except ValueError:  # 29 February
            decade = last.replace(year=last.year - 10, day=28)
        start = max(first, decade + timedelta(days=1))
        pieces.append((start, last))
        last = start - timedelta(days=1)
    return pieces


_running: set[tuple[str, str]] = set()
_running_lock = threading.Lock()


@contextlib.contextmanager
def _only_one(db: Path, key: str) -> Iterator[None]:
    mark = (str(db.resolve()), key)
    with _running_lock:
        if mark in _running:
            raise RefreshRunning("this instrument is already being refreshed")
        _running.add(mark)
    try:
        yield
    finally:
        with _running_lock:
            _running.discard(mark)


def refresh(db: str | Path, data_dir: str | Path, instrument_key: str, token: str, *,
            fetch: Fetch = vendor.urllib_fetch, now: Now = ist_now,
            pacer: Pacer = vendor.PACER) -> Outcome:
    """Refresh one instrument's series in the store at `db`, keeping raw answers under `data_dir`.

    Raises RefreshRunning if the same instrument is being refreshed already, and RefreshFailed
    when no bars could be written; the series that was current then still is.
    """
    db = Path(db)
    check_key(instrument_key)
    if not vendor.token_is_usable(token):
        raise ValueError("the access token is empty or has characters a bearer token cannot have")
    with _only_one(db, instrument_key):
        conn = connect(db)
        try:
            conn.execute("PRAGMA busy_timeout = 30000")
            run = _Run(conn, Path(data_dir), instrument_key, fetch, now, pacer)
            return run.go(token)
        finally:
            conn.close()


class _Run:
    """One refresh. The token is handed from call to call and is never kept on this object."""

    def __init__(self, conn: sqlite3.Connection, data_dir: Path, key: str, fetch: Fetch,
                 now: Now, pacer: Pacer) -> None:
        self.conn = conn
        self.data_dir = data_dir
        self.key = key
        self.fetch = fetch
        self.now = now
        self.pacer = pacer
        started = now()
        # The series carries the time the refresh started, not the time its last answer came: the
        # split rule asks which sessions were over at that pull, and `through` was fixed here.
        self.started_at = _iso(started)
        self.through = last_finished_session(started)
        self.requests = 0

    def go(self, token: str) -> Outcome:
        current = self._current()
        if current is None:
            return self._pull_whole(token, None, None, frozenset())
        split = self._split_since(current)
        if split is not None:
            return self._pull_whole(token, current, split, frozenset())
        if current.last_date >= self.through.isoformat():
            return self._nothing_new(current, 0)
        return self._top_up(token, current)

    # --- the two ways to pull -------------------------------------------------

    def _top_up(self, token: str, current: _Series) -> Outcome:
        overlap = self._last_bars(current.series_id)
        start = date.fromisoformat(min(overlap))
        answers = self._ask_for(token, ranges(start, self.through))
        served = _merge(answers)
        if not served:
            self._fail("absent", "absent", "Upstox served no candles for days it had served before",
                       answers)
        found = _compare(overlap, served, current.last_date)
        if found.reason is not None:
            reason = f"{found.reason}, so the history was pulled again"
            self._record(answers, "content", f"{found.reason}; not added to series {current.series_id}")
            return self._pull_whole(token, current, reason, found.missing)

        new = [bar for day, bar in sorted(served.items()) if day > current.last_date]
        volumes = (f"; volume differs from the stored bar on {found.volumes} of the days compared"
                   if found.volumes else "")
        if not new:
            # Nothing at all is written for an answer whose very bytes are already in the store.
            fresh = [answer for answer in answers if not answer.seen]
            self._record(fresh, "unchanged", f"nothing new for series {current.series_id}{volumes}")
            return self._nothing_new(current, found.volumes)
        with self._writing(current, answers):
            source_id = self._sources(
                answers, "content", f"{len(new)} bars added to series {current.series_id}{volumes}")
            self._insert_bars(current.series_id, new)
            self.conn.execute(
                "UPDATE price_series SET last_date = ?, fetched_at = ?, source_id = ?"
                " WHERE series_id = ?",
                (new[-1].session_date, self.started_at, source_id, current.series_id))
        return self._outcome("topped_up", None, current.series_id, None, new, found.volumes)

    def _pull_whole(self, token: str, old: _Series | None, reason: str | None,
                    known_missing: frozenset[str]) -> Outcome:
        answers = self._ask_for(token, ranges(HISTORY_START, self.through))
        served = _merge(answers)
        bars = [bar for _, bar in sorted(served.items())]
        if not bars:
            self._fail("absent", "absent", "Upstox served no candles for this instrument", answers)
        hole = _hole(answers)
        if hole is not None:
            self._fail("short", "refused", hole, answers)
        if old is not None:
            short = self._shorter(old, bars, known_missing)
            if short is not None:
                self._fail("short", "refused",
                           f"{reason}; the new history {short}, so the old series stays", answers)
        with self._writing(old, answers):
            series_id = int(self.conn.execute(
                "INSERT INTO price_series (instrument_key, vendor, interval, adjustment,"
                " first_date, last_date, fetched_at) VALUES (?, ?, 'day', ?, ?, ?, ?)",
                (self.key, VENDOR, ADJUSTMENT, bars[0].session_date, bars[-1].session_date,
                 self.started_at)).lastrowid)
            because = f"; {reason}" if reason else ""
            source_id = self._sources(answers, "content", f"read into series {series_id}{because}")
            self.conn.execute("UPDATE price_series SET source_id = ? WHERE series_id = ?",
                              (source_id, series_id))
            self._insert_bars(series_id, bars)
            if old is not None:
                self.conn.execute("UPDATE price_series SET superseded_by = ? WHERE series_id = ?",
                                  (series_id, old.series_id))
        return self._outcome("first_pull" if old is None else "repulled", reason, series_id,
                             old and old.series_id, bars, 0)

    # --- asking ---------------------------------------------------------------

    def _ask_for(self, token: str, pieces: list[tuple[date, date]]) -> list[_Answer]:
        """One request per piece. A failure is recorded with the answers before it, then raised."""
        answers: list[_Answer] = []
        for first, last in pieces:
            url = vendor.candle_url(self.key, first, last)
            locator, sha256, failure = url, None, None
            self.pacer.wait()
            self.requests += 1
            try:
                body = vendor.ask(url, token, self.fetch)
                at = self.now()
                sha256 = hashlib.sha256(body).hexdigest()
                locator, seen = self._keep(at, sha256, body)
                bars = vendor.parse(body, first, last)
                answers.append(_Answer(first, last, locator, sha256, _iso(at), seen, bars))
            except VendorFailure as exc:
                failure = exc
            if failure is not None:
                at = self.now()
                words = f"{failure.words}; asked for {first} to {last}"
                with self._transaction():
                    self._sources(answers, "content", "kept but not used: a later request failed")
                    self._source(locator, sha256, _iso(at), failure.outcome, words)
                raise RefreshFailed(failure.kind, failure.words)
        return answers

    def _keep(self, at: datetime, sha256: str, body: bytes) -> tuple[str, bool]:
        """Where this answer is kept, and whether the store already has it as a good answer."""
        prefix = raw.folder_locator(self.key)
        rows = self.conn.execute(
            "SELECT locator, outcome FROM source WHERE kind = ? AND sha256 = ?"
            " AND substr(locator, 1, ?) = ? ORDER BY source_id",
            (SOURCE_KIND, sha256, len(prefix), prefix)).fetchall()
        for row in rows:
            if raw.holds(self.data_dir / row["locator"], body):
                good = any(r["outcome"] in ("content", "unchanged") for r in rows)
                return row["locator"], good
        return raw.keep(self.data_dir, self.key, at, body), False

    # --- reading --------------------------------------------------------------

    def _current(self) -> _Series | None:
        rows = self.conn.execute(
            "SELECT series_id, first_date, last_date, fetched_at FROM price_series"
            " WHERE instrument_key = ? AND vendor = ? AND interval = 'day' AND adjustment = ?"
            " AND superseded_by IS NULL", (self.key, VENDOR, ADJUSTMENT)).fetchall()
        if len(rows) > 1:
            raise RefreshFailed("store", "the store has more than one current series for this instrument")
        return _Series(*rows[0]) if rows else None

    def _last_bars(self, series_id: int) -> dict[str, Bar]:
        rows = self.conn.execute(
            "SELECT session_date, open, high, low, close, volume FROM price_bar"
            " WHERE series_id = ? ORDER BY session_date DESC LIMIT ?",
            (series_id, OVERLAP_SESSIONS)).fetchall()
        return {row["session_date"]: Bar(*row) for row in rows}

    def _split_since(self, current: _Series) -> str | None:
        """A split or bonus whose ex-date session has finished since the last pull, in words.

        It waits for that session to finish because Upstox may adjust at any time on the ex-date:
        a re-pull made that morning could be neither the old history nor the new one.
        """
        pulled_through = last_finished_session(datetime.fromisoformat(current.fetched_at))
        row = self.conn.execute(
            "SELECT ca.kind, ca.ex_date FROM corporate_action ca JOIN company_alias a"
            " ON a.company_id = ca.company_id AND a.kind = 'isin' AND a.value = ?"
            " WHERE ca.kind IN ('split', 'bonus') AND ca.ex_date > ? AND ca.ex_date <= ?"
            " ORDER BY ca.ex_date DESC LIMIT 1",
            (self.key.partition("|")[2], pulled_through.isoformat(), self.through.isoformat()),
        ).fetchone()
        if row is None:
            return None
        return f"a {row['kind']} went ex on {row['ex_date']}, after the last pull"

    def _shorter(self, old: _Series, bars: list[Bar], known_missing: frozenset[str]) -> str | None:
        """Why the new history may not replace the old one, or None if it may."""
        if bars[0].session_date > old.first_date:
            return f"starts later ({bars[0].session_date}, not {old.first_date})"
        if bars[-1].session_date < old.last_date:
            return f"ends earlier ({bars[-1].session_date}, not {old.last_date})"
        had = {row[0] for row in self.conn.execute(
            "SELECT session_date FROM price_bar WHERE series_id = ?", (old.series_id,))}
        if len(bars) < len(had):
            return f"is shorter ({len(bars)} sessions, not {len(had)})"
        # A session both answers leave out is one Upstox has withdrawn; any other is a gap.
        lost = sorted(had - {bar.session_date for bar in bars} - known_missing)
        return f"has no {lost[0]}, which the old one has" if lost else None

    # --- writing --------------------------------------------------------------

    @contextlib.contextmanager
    def _transaction(self) -> Iterator[None]:
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            yield

    @contextlib.contextmanager
    def _writing(self, expected: _Series | None, answers: list[_Answer]) -> Iterator[None]:
        """The transaction that writes bars, entered only if the series read at the start is still
        the current one: another process may have refreshed it while the requests were out."""
        with self._transaction():
            same = self._current() == expected
            if same:
                yield
        if not same:
            self._fail("overtaken", "refused",
                       "the series changed in the store during the refresh; nothing was added", answers)

    def _record(self, answers: list[_Answer], outcome: str, detail: str) -> None:
        if answers:
            with self._transaction():
                self._sources(answers, outcome, detail)

    def _fail(self, kind: str, outcome: str, words: str, answers: list[_Answer]) -> None:
        self._record(answers, outcome, words)
        raise RefreshFailed(kind, words)

    def _sources(self, answers: list[_Answer], outcome: str, detail: str) -> int | None:
        """One row per answer; the id returned is the newest range's, which is asked for first."""
        ids = [self._source(a.locator, a.sha256, a.fetched_at, outcome,
                            f"day candles {a.first} to {a.last}, {len(a.bars)} bars: {detail}")
               for a in answers]
        return ids[0] if ids else None

    def _source(self, locator: str, sha256: str | None, at: str, outcome: str, detail: str) -> int:
        self.conn.execute(
            "INSERT INTO source (kind, locator, sha256, fetched_at, outcome, detail)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (SOURCE_KIND, locator, sha256, at, outcome, detail))
        return int(self.conn.execute(
            "SELECT source_id FROM source WHERE kind = ? AND locator = ?"
            " AND ifnull(sha256, '') = ifnull(?, '') AND fetched_at = ?",
            (SOURCE_KIND, locator, sha256, at)).fetchone()[0])

    def _insert_bars(self, series_id: int, bars: list[Bar]) -> None:
        self.conn.executemany(
            "INSERT INTO price_bar (series_id, session_date, open, high, low, close, volume)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(series_id, bar.session_date, *bar.prices, bar.volume) for bar in bars])

    # --- the answer -----------------------------------------------------------

    def _nothing_new(self, current: _Series, volumes: int) -> Outcome:
        return self._outcome("nothing_new", None, current.series_id, None, [], volumes)

    def _outcome(self, what: str, reason: str | None, series_id: int, supersedes: int | None,
                 added: list[Bar], volumes: int) -> Outcome:
        first, last, count = self.conn.execute(
            "SELECT min(session_date), max(session_date), count(*) FROM price_bar"
            " WHERE series_id = ?", (series_id,)).fetchone()
        return Outcome(
            what=what, reason=reason, instrument_key=self.key, series_id=series_id,
            supersedes=supersedes, first_date=first, last_date=last, bars=count,
            bars_added=len(added),
            added_from=added[0].session_date if added else None,
            added_to=added[-1].session_date if added else None,
            checked_through=self.through.isoformat(), volume_differences=volumes,
            requests=self.requests)


@dataclass(frozen=True)
class _Comparison:
    reason: str | None  # why the two do not agree; None when they do
    missing: frozenset[str]  # stored days the answer leaves out
    volumes: int  # days whose prices agree and whose volume does not


def _compare(stored: dict[str, Bar], served: dict[str, Bar], last_date: str) -> _Comparison:
    """The stored overlap against the same days as served now.

    A volume that differs beside prices that agree is counted and otherwise left alone: a split
    moves every price, so it is a late correction to one bar and not a re-adjusted history.
    """
    missing = frozenset(stored) - frozenset(served)
    extra = {day for day in served if day <= last_date} - set(stored)
    moved = [day for day in sorted(stored) if day in served
             and any(abs(a - b) > PRICE_TOLERANCE
                     for a, b in zip(stored[day].prices, served[day].prices))]
    volumes = sum(1 for day in stored
                  if day in served and stored[day].volume != served[day].volume)
    reason = None
    if moved:
        day = moved[0]
        reason = (f"Upstox's prices for {len(moved)} of the last {len(stored)} stored sessions have"
                  f" changed (close on {day}: {stored[day].close:g} stored,"
                  f" {served[day].close:g} now)")
    elif missing:
        reason = f"Upstox no longer serves {min(missing)}, which is stored"
    elif extra:
        reason = f"Upstox now serves {min(extra)}, which is not stored"
    return _Comparison(reason, missing, volumes)


def _merge(answers: list[_Answer]) -> dict[str, Bar]:
    return {bar.session_date: bar for answer in answers for bar in answer.bars}


def _hole(answers: list[_Answer]) -> str | None:
    """An empty range before the first bar is a stock not yet listed; one between two that have
    bars is years missing."""
    filled = [index for index, answer in enumerate(answers) if answer.bars]
    for index in range(filled[0], filled[-1]):
        if not answers[index].bars:
            return (f"Upstox served no candles from {answers[index].first} to {answers[index].last}"
                    " but did before and after")
    return None


def _iso(at: datetime) -> str:
    return at.astimezone(IST).isoformat(timespec="seconds")
