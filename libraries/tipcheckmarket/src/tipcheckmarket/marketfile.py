"""`market.sqlite`: the market's daily closes and the averages worked out from them.

A file of its own beside the store, because four million prices do not belong in the one the app
opens at every start. Everything in it can be made again from NSE's files, so it has no migrations: a
file of another version is refused, and is made afresh.

A session's closes are two packed lists, the listings' numbers and their closes in paise, so that a
day is one row and eight bytes a share. NSE's closes are whole paise, which the load checks.
"""

from __future__ import annotations

import sqlite3
import sys
from array import array
from dataclasses import astuple, dataclass, fields
from pathlib import Path
from typing import Iterable

from .actions import Action, IsinChange
from .rule import WINDOWS, Average, Session

FILE_NAME = "market.sqlite"
VERSION = 1
_RULE = "average-stock/1 windows "
RULE = f"{_RULE}{','.join(map(str, WINDOWS))}"
"""What the averages in a file were worked out by. Another rule or another window is worked out again."""

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE listing (
  listing_id INTEGER PRIMARY KEY,
  isin TEXT NOT NULL, symbol TEXT NOT NULL,
  UNIQUE (isin, symbol)
);
CREATE TABLE session (
  day TEXT PRIMARY KEY,
  file TEXT NOT NULL, sha256 TEXT NOT NULL,  -- NSE's file, and of the CSV itself, not of its zip
  listings BLOB NOT NULL, closes BLOB NOT NULL
) WITHOUT ROWID;
CREATE TABLE action (symbol TEXT NOT NULL, ex_date TEXT NOT NULL, purpose TEXT NOT NULL);
CREATE TABLE isin_change (first_date TEXT NOT NULL, old TEXT NOT NULL, new TEXT NOT NULL);
CREATE TABLE average (
  bought TEXT NOT NULL, window INTEGER NOT NULL, sold TEXT NOT NULL,
  average REAL NOT NULL, median REAL NOT NULL,
  stocks INTEGER NOT NULL, unexplained INTEGER NOT NULL, under_one_rupee INTEGER NOT NULL,
  on_last_price INTEGER NOT NULL,
  PRIMARY KEY (bought, window)
) WITHOUT ROWID;
"""
_AVERAGE = ", ".join(field.name for field in fields(Average))


class NotAMarketFile(RuntimeError):
    """The file is not one this TipCheck can read."""


@dataclass(frozen=True)
class Missing:
    """Why there is no average, in the store's own status vocabulary and in words."""

    status: str
    reason: str


class MarketFile:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._numbers: dict[tuple[str, str], int] = {}  # each listing's, as far as it was looked up

    @classmethod
    def read(cls, data_dir: str | Path) -> "MarketFile | Missing":
        """The file in this data folder, to read only, or why there is none."""
        path = Path(data_dir) / FILE_NAME
        if not path.exists():
            return Missing("unavailable", "NSE's daily files for the whole market are not loaded on this computer")
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
        try:
            return cls(_checked(conn))
        except (NotAMarketFile, sqlite3.DatabaseError) as error:
            conn.close()
            return Missing("unavailable", f"{FILE_NAME} cannot be read: {error}")

    @classmethod
    def write(cls, data_dir: str | Path) -> "MarketFile":
        """The file in this data folder, made if it is not there. The caller commits."""
        path = Path(data_dir) / FILE_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                for statement in _SCHEMA.split(";\n"):
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {VERSION}")
            return cls(_checked(conn))
        except BaseException:
            conn.close()
            raise

    def close(self) -> None:
        self.conn.close()

    # Reading one average ---------------------------------------------------

    def average(self, bought: str, window: int) -> Average | Missing:
        """The average and the median stock bought at `bought`'s close and held `window` sessions."""
        row = self.conn.execute(
            f"SELECT {_AVERAGE} FROM average WHERE bought = ? AND window = ?", (bought, window)
        ).fetchone()
        if row is not None:
            return Average(*row)
        first, last = self.span()
        if first is None or window not in WINDOWS:
            return Missing("not_computed", f"no average is worked out for {window} sessions")
        if (older := self.without(window)) is not None:
            return older
        if bought < first:
            return Missing("before_price_history", f"NSE's daily files held here start on {first}")
        held = self.conn.execute("SELECT 1 FROM session WHERE day = ?", (bought,)).fetchone()
        if held is None and bought <= last:
            return Missing("unavailable", f"NSE's daily files have no session on {bought}")
        return Missing(
            "unavailable", f"NSE's daily files held here end on {last}, before {_sessions(window)} had passed"
        )

    def without(self, window: int) -> Missing | None:
        """Why this file has no average for the window on any day, or None when it was made with it:
        one made before the window was added keeps the others until the folder is loaded again."""
        made_by, _, _ = (self.meta("averages_from") or RULE).partition(" over ")
        if str(window) in made_by.removeprefix(_RULE).split(","):
            return None
        return Missing("unavailable", f"{FILE_NAME} was made before the average over {_sessions(window)} was added; "
                       "load NSE's daily files again")

    def span(self) -> tuple[str | None, str | None]:
        """The first and the last session held."""
        return self.conn.execute("SELECT min(day), max(day) FROM session").fetchone()

    def meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row and row[0]

    # What the load reads and writes ----------------------------------------

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def held(self) -> dict[str, str]:
        """Each session held, and the sha256 of its CSV."""
        return dict(self.conn.execute("SELECT day, sha256 FROM session ORDER BY day"))

    def put_session(self, session: Session, file: str, sha256: str) -> None:
        numbers = [self._number(share) for share in session.shares]
        paise = [round(close * 100) for close in session.closes]
        self.conn.execute(
            "INSERT OR REPLACE INTO session VALUES (?, ?, ?, ?, ?)",
            (session.day, file, sha256, _pack(numbers), _pack(paise)),
        )

    def _number(self, share: tuple[str, str]) -> int:
        if share not in self._numbers:
            self.conn.execute("INSERT OR IGNORE INTO listing (isin, symbol) VALUES (?, ?)", share)
            self._numbers[share] = self.conn.execute(
                "SELECT listing_id FROM listing WHERE isin = ? AND symbol = ?", share
            ).fetchone()[0]
        return self._numbers[share]

    def sessions(self) -> list[Session]:
        """Every session held, in order."""
        listings = {row[0]: (row[1], row[2]) for row in self.conn.execute("SELECT * FROM listing")}
        return [
            Session(day, [listings[n] for n in _unpack(numbers)], [p / 100 for p in _unpack(paise)])
            for day, numbers, paise in self.conn.execute(
                "SELECT day, listings, closes FROM session ORDER BY day")
        ]

    def put_lists(self, actions: Iterable[Action], changes: Iterable[IsinChange]) -> None:
        self.conn.execute("DELETE FROM action")
        self.conn.execute("DELETE FROM isin_change")
        self.conn.executemany("INSERT INTO action VALUES (?, ?, ?)", map(astuple, actions))
        self.conn.executemany("INSERT INTO isin_change VALUES (?, ?, ?)", map(astuple, changes))

    def lists(self) -> tuple[list[Action], list[IsinChange]]:
        return (
            [Action(*row) for row in self.conn.execute("SELECT * FROM action ORDER BY rowid")],
            [IsinChange(*row) for row in self.conn.execute("SELECT * FROM isin_change ORDER BY rowid")],
        )

    def put_averages(self, rows: Iterable[Average]) -> int:
        self.conn.execute("DELETE FROM average")
        marks = ", ".join("?" for _ in fields(Average))
        return self.conn.executemany(
            f"INSERT INTO average ({_AVERAGE}) VALUES ({marks})", map(astuple, rows)
        ).rowcount


def _sessions(window: int) -> str:
    return f"{window} session{'' if window == 1 else 's'}"


def _checked(conn: sqlite3.Connection) -> sqlite3.Connection:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version != VERSION:
        raise NotAMarketFile(
            f"it is version {version} and this TipCheck reads {VERSION}; delete it and load NSE's files again"
        )
    return conn


def _pack(numbers: list[int]) -> bytes:
    """Four bytes each, little-endian on every machine, so the file can be copied between them."""
    packed = array("I", numbers)
    if sys.byteorder == "big":
        packed.byteswap()
    return packed.tobytes()


def _unpack(data: bytes) -> array:
    numbers = array("I")
    numbers.frombytes(data)
    if sys.byteorder == "big":
        numbers.byteswap()
    return numbers
