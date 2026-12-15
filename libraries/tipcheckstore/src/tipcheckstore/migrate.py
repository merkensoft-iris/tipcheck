"""Opening the store, and moving it forward a version at a time.

`PRAGMA user_version` is the store's own version number. A fresh file is built from `schema.sql`
and stamped with `SCHEMA_VERSION`; an existing file is stepped forward by the migrations in
`MIGRATIONS`, one version at a time, each in its own transaction. A file from a *newer* TipCheck
is refused rather than opened, because this code cannot know what its tables mean.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable

SCHEMA_VERSION = 1

_SCHEMA_SQL = Path(__file__).with_name("schema.sql")

# version n-1 -> n. Each entry runs inside its own transaction and leaves user_version at n.
# Keep a migration additive where the data allows it: the raw layers are append-only, so a
# column added here can be backfilled from `source` and `filing` without a re-fetch.
MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {}


class SchemaTooNew(RuntimeError):
    """The file was written by a newer TipCheck than this one."""


def connect(path: str | Path, *, read_only: bool = False) -> sqlite3.Connection:
    """Open the store at `path`, creating or migrating it, and return the connection.

    WAL so a read never blocks behind the writer, and foreign keys on so a lineage row can
    never point at an answer that is not there.
    """
    path = Path(path)
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if not read_only:
        conn.execute("PRAGMA journal_mode = WAL")
        migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    """Bring `conn` up to `SCHEMA_VERSION` and return the version it now holds."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise SchemaTooNew(
            f"the store is at schema version {version}, this TipCheck knows {SCHEMA_VERSION}"
        )
    if version == 0:
        with conn:
            conn.executescript(_SCHEMA_SQL.read_text(encoding="utf-8"))
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        return SCHEMA_VERSION
    while version < SCHEMA_VERSION:
        step = MIGRATIONS[version + 1]
        with conn:
            step(conn)
            conn.execute(f"PRAGMA user_version = {version + 1}")
        version += 1
    return version


def schema_meta(conn: sqlite3.Connection, key: str) -> str | None:
    """The value recorded under `key`, or None. `seed_version` is the one every slice reads."""
    row = conn.execute("SELECT value FROM schema_meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else row["value"]


def set_schema_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO schema_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
