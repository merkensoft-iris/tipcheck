"""Each answer as Upstox served it, gzipped under the data folder, written once."""

from __future__ import annotations

import gzip
import os
import tempfile
import threading
import zlib
from datetime import datetime
from pathlib import Path

from .instruments import folder_name

_LOCK = threading.Lock()


def folder_locator(instrument_key: str) -> str:
    """The instrument's folder, as a `source.locator` prefix relative to the data folder."""
    return f"raw/upstox/day/{folder_name(instrument_key)}/"


def keep(data_dir: Path, instrument_key: str, fetched_at: datetime, body: bytes) -> str:
    """Write `body` under its fetch time and return its locator. The file is on disk on return.

    The time is spelled without colons, which Windows does not allow in a file name. An answer
    that arrives in the same second as a different one gets `-2`, `-3` after the time; a file that
    is already there is never written over.
    """
    prefix = folder_locator(instrument_key)
    folder = data_dir / prefix
    folder.mkdir(parents=True, exist_ok=True)
    stamp = fetched_at.strftime("%Y-%m-%dT%H%M%S%z")
    with _LOCK:
        attempt = 1
        while True:
            name = f"{stamp}.json.gz" if attempt == 1 else f"{stamp}-{attempt}.json.gz"
            target = folder / name
            if not target.exists():
                _write(target, body)
                return prefix + name
            if holds(target, body):
                return prefix + name
            attempt += 1


def holds(path: Path, body: bytes) -> bool:
    """Whether the file at `path` is this very answer."""
    try:
        return gzip.decompress(path.read_bytes()) == body
    except (OSError, EOFError, zlib.error):
        return False


def _write(target: Path, body: bytes) -> None:
    handle, partial = tempfile.mkstemp(dir=target.parent, prefix=".", suffix=".partial")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(gzip.compress(body, mtime=0))
            out.flush()
            os.fsync(out.fileno())
        os.replace(partial, target)
    except BaseException:
        Path(partial).unlink(missing_ok=True)
        raise
