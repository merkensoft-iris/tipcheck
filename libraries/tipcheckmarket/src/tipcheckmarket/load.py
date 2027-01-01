"""Loading a folder of NSE's daily files into `market.sqlite`. The folder is only read; NSE is not asked.

What is taken from the folder, wherever in it the files are:

- the daily price files, zipped or not, in either layout and under NSE's own names, or as
  `tipcheck-bhavcopy` keeps them (`<date>.csv`);
- `corporate-actions.csv`, NSE's splits and bonuses, and `isin-changes-derived.csv`. A folder without
  them leaves the ones already held in place.

A load is whole or not at all, and it refuses a hole: with one session missing, every window over it
would be a day too long, and nothing in the answer would show it. NSE's file carries each share's
previous close, so a session that does not follow on from the one before it is found.
"""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
import zlib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from pathlib import Path
from typing import Callable

from nsebhavcopy import parse_csv, unzip

from .actions import BadList, read_actions, read_isin_changes
from .marketfile import FILE_NAME, RULE, MarketFile
from .rule import Report, Session, averages, is_ordinary_share

ACTIONS, CHANGES = "corporate-actions.csv", "isin-changes-derived.csv"

_OLDER = re.compile(r"cm(\d{2}[A-Z]{3}\d{4})bhav\.csv(?:\.zip)?", re.IGNORECASE)
_UDIFF = re.compile(r"BhavCopy_NSE_CM_0_0_0_(\d{8})_F_0000\.csv(?:\.zip)?")
_KEPT = re.compile(r"(\d{4}-\d{2}-\d{2})(?:\.corrected-\w+)?\.csv")

FOLLOWS_ON = 0.9
"""At least this share of a session's previous closes must be the closes of the session before it. It
is over 99% on real files; with a session missing it is a few in a hundred."""

WORKERS = 4


class LoadFailed(RuntimeError):
    """Nothing was written. The reason is in words."""


@dataclass(frozen=True)
class Loaded:
    sessions: int  # new or corrected in this load
    first: str
    last: str
    held: int
    averages: int  # worked out again; 0 when nothing had changed
    actions_through: str | None  # the last day of NSE's list of splits and bonuses
    report: Report | None


@dataclass(frozen=True)
class _Day:
    session: Session
    previous: list[float | None]
    file: str
    sha256: str


def load_folder(
    folder: str | Path,
    data_dir: str | Path,
    *,
    to: date | None = None,
    say: Callable[[str], None] = lambda words: None,
) -> Loaded:
    """Bring the folder's sessions, up to `to`, into the data folder's market file."""
    folder = Path(folder)
    files = find_files(folder, to)
    lists = _find_lists(folder)
    path = Path(data_dir) / FILE_NAME
    was_there = path.exists()
    market = MarketFile.write(data_dir)  # its transaction is open from here to the end
    whole = False
    try:
        held = market.held()
        say(f"{len(files)} daily files in the folder; {len(held)} sessions held already")
        new = _read(files, held, say)
        _check_order(new, held)
        sessions = _merged(market, held, new)
        _check_no_hole(sessions, new)
        for day in new:
            market.put_session(day.session, day.file, day.sha256)
        if lists is not None:
            _put_lists(market, *lists)
        actions, changes = market.lists()
        if market.meta("lists") is None:
            raise LoadFailed(f"the folder has no {ACTIONS} and {CHANGES}, and none are held: "
                             "without them every split and bonus would be left out as unexplained")  # fmt: skip
        if not sessions:
            raise LoadFailed("there is no daily price file in the folder, and no session is held")
        report, count = None, 0
        made_from = f"{RULE} over {_fingerprint(market)}"
        if market.meta("averages_from") != made_from:
            say(f"working out the averages over {len(sessions)} sessions")
            report = Report()
            count = market.put_averages(averages(sessions, actions, changes, report=report))
            market.set_meta("averages_from", made_from)
        market.conn.execute("COMMIT")
        whole = True
        return Loaded(
            len(new), sessions[0].day, sessions[-1].day, len(sessions), count,
            market.meta("actions_through"), report,
        )  # fmt: skip
    except (BadList, OSError) as error:
        raise LoadFailed(str(error)) from error
    finally:
        market.close()  # without the commit, this drops everything
        if not whole and not was_there:
            path.unlink(missing_ok=True)


# Finding the files -----------------------------------------------------------


def find_files(folder: Path, to: date | None = None) -> dict[str, Path]:
    """One price file a day, by the date in its name."""
    if not folder.is_dir():
        raise LoadFailed(f"{folder} is not a folder")
    found: dict[str, tuple[tuple[int, str], Path]] = {}
    for path in folder.rglob("*"):
        named = _day_and_rank(path.name)
        if named is None or not path.is_file():
            continue
        day, rank = named
        # Where a day has several: a file fetched here before NSE's own copies, a correction first of
        # all, and NSE's newer layout before the older. The two agree on the day both were published.
        if (to is None or day <= to.isoformat()) and (day not in found or rank > found[day][0]):
            found[day] = (rank, path)
    return {day: path for day, (_, path) in sorted(found.items())}


def _day_and_rank(name: str) -> tuple[str, tuple[int, str]] | None:
    try:
        if match := _OLDER.fullmatch(name):
            text = match[1].title()
            return datetime.strptime(text, "%d%b%Y").date().isoformat(), (0, "")
        if match := _UDIFF.fullmatch(name):
            return datetime.strptime(match[1], "%Y%m%d").date().isoformat(), (1, "")
        if match := _KEPT.fullmatch(name):
            return date.fromisoformat(match[1]).isoformat(), (2, name.removesuffix(".csv"))
    except ValueError:
        pass
    return None


def _find_lists(folder: Path) -> tuple[Path, Path] | None:
    found = {}
    for name in (ACTIONS, CHANGES):
        paths = [path for path in folder.rglob(name) if path.is_file()]
        if len(paths) > 1:
            raise LoadFailed(f"the folder has {len(paths)} files named {name}, and only one can be right")
        found[name] = paths[0] if paths else None
    if (found[ACTIONS] is None) != (found[CHANGES] is None):
        raise LoadFailed(f"the folder has one of {ACTIONS} and {CHANGES}; they are used together")
    return None if found[ACTIONS] is None else (found[ACTIONS], found[CHANGES])


def _put_lists(market: MarketFile, actions: Path, changes: Path) -> None:
    listed, through = read_actions(actions)
    market.put_lists(listed, read_isin_changes(changes))
    market.set_meta("lists", ", ".join(
        f"{path.name} {hashlib.sha256(path.read_bytes()).hexdigest()}" for path in (actions, changes)
    ))  # fmt: skip
    market.set_meta("actions_through", through or "")


# Reading them ------------------------------------------------------------------


def _read(files: dict[str, Path], held: dict[str, str], say) -> list[_Day]:
    """The days not held yet, or held with other contents, oldest first."""
    jobs = [(day, path, held.get(day)) for day, path in files.items()]
    workers = min(WORKERS, os.cpu_count() or 1)
    days: list[_Day] = []
    done = 0
    with _Pool(workers if len(jobs) > 50 else 0) as run:
        for result in run(_read_one, jobs):
            done += 1
            if done % 250 == 0:
                say(f"read {done} of {len(jobs)}")
            if isinstance(result, str):
                raise LoadFailed(result)
            if result is not None:
                days.append(result)
    return days


class _Pool:
    """`map` over some processes, or in this one when there is little to do."""

    def __init__(self, workers: int):
        self._pool = ProcessPoolExecutor(workers) if workers > 1 else None

    def __enter__(self):
        return partial(self._pool.map, chunksize=20) if self._pool else map

    def __exit__(self, *_) -> None:
        if self._pool:
            self._pool.shutdown(cancel_futures=True)


def _read_one(job: tuple[str, Path, str | None]) -> _Day | str | None:
    """One file's shares; None when it is the one held; words when it cannot be used."""
    day, path, held_sha = job
    try:
        data = path.read_bytes()
        csv = unzip(data) if path.suffix == ".zip" else data
        sha = hashlib.sha256(csv).hexdigest()
        if sha == held_sha:
            return None
        parsed = parse_csv(csv, date.fromisoformat(day))
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error) as error:
        return f"{path.name}: {error}"
    if parsed.unreadable:
        return f"{path.name}: {len(parsed.unreadable)} rows did not parse ({parsed.unreadable[0]})"
    bars = [bar for bar in parsed.bars.values() if is_ordinary_share(bar.isin)]
    if not bars:
        return f"{path.name}: no ordinary share in it"
    for bar in bars:
        if round(bar.close * 100) / 100 != bar.close:
            return f"{path.name}: {bar.symbol}'s close {bar.close} is not in whole paise"
    session = Session(day, [(bar.isin, bar.symbol) for bar in bars], [bar.close for bar in bars])
    return _Day(session, [bar.previous_close for bar in bars], path.name, sha)


# Refusing a hole -----------------------------------------------------------------


def _check_order(new: list[_Day], held: dict[str, str]) -> None:
    """New days go after the ones held. An earlier one would be a hole in what is held."""
    last = max(held, default="")
    early = [day.session.day for day in new if day.session.day not in held and day.session.day < last]
    if early:
        raise LoadFailed(f"{early[0]} is before {last}, the last session held, and was not held: to start "
                         "earlier, delete market.sqlite and load the whole folder again")  # fmt: skip


def _merged(market: MarketFile, held: dict[str, str], new: list[_Day]) -> list[Session]:
    by_day = {session.day: session for session in (market.sessions() if held else ())}
    by_day.update((day.session.day, day.session) for day in new)
    return [by_day[day] for day in sorted(by_day)]


def _check_no_hole(sessions: list[Session], new: list[_Day]) -> None:
    previous = {day.session.day: day for day in new}
    for before, session in zip(sessions, sessions[1:]):
        if session.day not in previous:
            continue
        closes = {isin: close for (isin, _), close in zip(before.shares, before.closes)}
        compared = [
            closes[isin] == was
            for (isin, _), was in zip(session.shares, previous[session.day].previous)
            if was is not None and isin in closes
        ]
        if not compared or sum(compared) < FOLLOWS_ON * len(compared):
            raise LoadFailed(
                f"{session.day} does not follow on from {before.day}: {sum(compared)} of {len(compared)} "
                "previous closes in NSE's file agree, so a session between them is missing"
            )


def _fingerprint(market: MarketFile) -> str:
    """Of everything the averages are worked out from."""
    parts = [f"{day} {sha}" for day, sha in market.held().items()] + [market.meta("lists") or ""]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()
