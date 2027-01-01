"""The store the sidecar serves: made ready once at start, then opened read-only for every read.

The app's database lives under Electron's user-data directory, never inside the app bundle. On a
first run the file is not there yet, so it is built from the committed seed pack with the store's
own loader — into a `.preparing` file beside it, renamed into place only once the load finished,
so an interrupted first run leaves no half-loaded store that a later start would take as ready.
A store that is already there takes the app's seed pack only when the pack is a newer version, in
one transaction: a load that fails or is killed leaves the store as it was, and it is served so.
Either way the evidence pack is then checked against its header and loaded (`tipcheckstore.evidence`),
which records its version and date; one that cannot be is a reason on a store still served.

The sidecar writes answers only through the libraries' save routine: `save.py` stays the only
writer of those tables, called by the checks thread on a writing connection of its own, and the
connections the read routes use are `query_only`. The price refresh opens a writing connection of
its own, inside `upstoxday`.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from tipcheckstore import connect, evidence, schema_meta
from tipcheckstore.loadseed import load_newer_seed, load_seed

PREPARING = "preparing"
READY = "ready"
FAILED = "failed"


@dataclass
class StoreState:
    """Where the store is in its preparation, as /health reports it.

    `reason` says why it failed; on a ready store, why a different seed pack was not loaded.
    """

    db: Path
    seed: Path
    state: str = PREPARING
    reason: str | None = None
    seed_version: str | None = None
    built_from_seed: bool = False
    seconds: float | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def as_dict(self) -> dict:
        with self._lock:
            return {
                "state": self.state,
                "reason": self.reason,
                "seed_version": self.seed_version,
                "built_from_seed": self.built_from_seed,
                "seconds": self.seconds,
            }

    def _set(self, **changes) -> None:
        with self._lock:
            for key, value in changes.items():
                setattr(self, key, value)


def prepare(state: StoreState) -> None:
    """Make `state.db` ready to read: built from `state.seed`, or brought up to it if it is newer.

    Never raises: a failure is recorded on `state` in words, and the routes answer 503 with it.
    """
    started = time.monotonic()
    try:
        built = False
        reason = None
        if not state.db.exists():
            _build_from_seed(state.db, state.seed)
            built = True
        conn = connect(state.db)  # migrates an older file forward; refuses a newer one
        try:
            version = schema_meta(conn, "seed_version")
            if version is None:
                # A store that exists but was never seeded (made by hand, or by an older tool):
                # the load is idempotent, so loading it now is safe.
                load_seed(conn, state.seed)
                version = schema_meta(conn, "seed_version")
                built = True
            elif not built:
                try:
                    load_newer_seed(conn, state.seed)
                except Exception as exc:  # noqa: BLE001 - the store it had is still good to serve
                    reason = (
                        f"the seed pack {state.seed.name} was not loaded, and the store stays on"
                        f" {version}: {type(exc).__name__}: {exc}"
                    )
                version = schema_meta(conn, "seed_version")
            try:
                evidence.load_pack(conn, evidence.read_pack(state.seed))
            except Exception as exc:  # noqa: BLE001 - the cards then say the pack is undated
                reason = "; ".join(filter(None, (
                    reason, f"the evidence pack {evidence.CURRENT} was not loaded: {type(exc).__name__}: {exc}")))
        finally:
            conn.close()
        state._set(
            state=READY,
            reason=reason,
            seed_version=version,
            built_from_seed=built,
            seconds=round(time.monotonic() - started, 2),
        )
    except Exception as exc:  # noqa: BLE001 - every failure becomes the state the UI shows
        state._set(state=FAILED, reason=f"{type(exc).__name__}: {exc}")


def _build_from_seed(db: Path, seed: Path) -> None:
    if not seed.is_dir():
        raise FileNotFoundError(f"the seed pack {seed} is not there")
    db.parent.mkdir(parents=True, exist_ok=True)
    partial = db.with_name(db.name + ".preparing")
    _remove_with_sidecars(partial)
    conn = connect(partial)
    try:
        load_seed(conn, seed)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    _remove_with_sidecars(partial, keep_main=True)
    os.replace(partial, db)


def _remove_with_sidecars(path: Path, *, keep_main: bool = False) -> None:
    suffixes = ("-wal", "-shm", "-journal") if keep_main else ("", "-wal", "-shm", "-journal")
    for suffix in suffixes:
        Path(str(path) + suffix).unlink(missing_ok=True)


def open_read(db: Path) -> sqlite3.Connection:
    """A connection that can only read: the read routes' one way into the store."""
    conn = connect(db, read_only=True)
    conn.execute("PRAGMA query_only = ON")
    return conn
