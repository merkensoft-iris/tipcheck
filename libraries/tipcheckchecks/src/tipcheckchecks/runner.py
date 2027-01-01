"""The check runner: run the report's checks for one company, one `check_run` per check, and say
how far it has got while it runs.

A check is a module in `tipcheckchecks.checks` that defines `CHECK`: an object with a `check_id`,
a `version`, a `title`, its `card_order` on the report, its `params` (JSON text), and
`run(ctx) -> Finished`. The runner finds every such module itself (`registered`), so a later check
is added by adding its module, and nothing here changes.

What the runner guarantees, whatever a check does:

- the check's version is in `check_def` before it runs, because every answer and run names it;
- **one `check_run` per check**, written through `tipcheckstore.save_run` (the only writer of
  answers and runs, `docs/store.md`). A check that saved its own run says so (`Finished.outcome`);
  one that could not run, or that raised, gets a run of its own here, `cant_run` or `failed`, with
  the reason in words, and no answer. A `done` run that found nothing new writes no row and moves
  `last_checked_at` on the latest one (`save.py` rule 6), so the card can say "checked, nothing new";
- the first refusal from NSE, handed back (`Finished.nse_refused`) or recorded on the context
  (`Context.nse_refused`) by a check that then raised, means no later check in the run asks NSE;
- `Progress` is updated as each check starts, says what it is doing and ends, under a lock, so the
  sidecar can answer "how far has it got" from another thread.

Checks run one after another, in card order. A check never sees another's answers through the
runner; what it reads, it reads from the store.
"""

from __future__ import annotations

import importlib
import pkgutil
import sqlite3
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Protocol, Sequence

from tipcheckstore.save import RunOutcome, RunSpec, save_run

from . import checks as checks_package

IST = timezone(timedelta(hours=5, minutes=30))
ORIGIN = "app"
RUN_STATUSES = ("done", "partial", "cant_run", "failed")


def now_ist() -> str:
    return datetime.now(IST).replace(microsecond=0).isoformat()


@dataclass(frozen=True)
class Finished:
    """How one check ended. `status` is the run's own (`done`, `partial`, `cant_run`, `failed`);
    `said` is one line in words for the "Run the checks" screen. `outcome` is what `save_run` did
    when the check saved its own run; None means it saved nothing and the runner writes the run.
    `nse_refused` is NSE's refusal when the check met one: no later check in the run asks NSE."""

    status: str
    said: str
    reason: str | None = None
    outcome: RunOutcome | None = None
    nse_refused: str | None = None


@dataclass
class Context:
    """What a check is given: the store, the company, the data folder, the clock, the fetchers, and
    what the run's earlier checks left for it."""

    conn: sqlite3.Connection
    company_id: int
    data_dir: Path
    now: Callable[[], str]
    clock: Callable[[], datetime]
    say: Callable[[str], None]
    nse: SimpleNamespace | None = None
    """nsefilings (`tipcheckxbrl.fetch.load_nsefilings`), the one tool allowed to ask NSE; None when
    it is not set up here, and then `nse_missing` says why."""
    nse_missing: str | None = None
    nse_cli: Any = None  # nsefilings' client; None builds the real one (tests hand in a stand-in)
    shared: dict[str, Any] = field(default_factory=dict)
    """One dict for every check in a run: what an earlier check did that a later one reuses, such as
    the results XBRL fetch (`xbrlfetch`), which a run makes once."""
    nse_refused: str | None = None
    """NSE's refusal, set by the check the moment it meets one, so the runner still stops asking NSE
    when the check raises afterwards and hands back no `Finished`."""

    def symbols(self) -> list[str]:
        """Every NSE symbol the company has had: its files are listed under each."""
        return [row["value"] for row in self.conn.execute(
            "SELECT value FROM company_alias WHERE company_id = ? AND kind = 'nse_symbol'"
            " ORDER BY ifnull(valid_from, ''), value",
            (self.company_id,),
        )]


class Check(Protocol):
    check_id: str
    version: str
    title: str
    card_order: int
    params: str

    def run(self, ctx: Context) -> Finished: ...


def registered() -> dict[str, Check]:
    """Every check in `tipcheckchecks.checks`, by id, in card order."""
    found: list[Check] = []
    for module in pkgutil.iter_modules(checks_package.__path__):
        check = getattr(importlib.import_module(f"{checks_package.__name__}.{module.name}"), "CHECK", None)
        if check is not None:
            found.append(check)
    return {check.check_id: check for check in sorted(found, key=lambda c: (c.card_order, c.check_id))}


@dataclass
class Step:
    """One check's line on the "Run the checks" screen."""

    check_id: str
    title: str
    card_order: int
    version: str
    state: str = "waiting"  # waiting | running | done | partial | cant_run | failed
    doing: str | None = None
    said: str | None = None
    reason: str | None = None
    run_id: int | None = None
    added: int = 0
    overwritten: int = 0
    kept: int = 0
    started_at: str | None = None
    finished_at: str | None = None


@dataclass
class Progress:
    """How far a run of the checks for one company has got. Read with `snapshot()` from any thread."""

    company_id: int
    started_at: str
    steps: list[Step] = field(default_factory=list)
    finished_at: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def update(self, step: Step, **changes: Any) -> None:
        with self._lock:
            for key, value in changes.items():
                setattr(step, key, value)

    def finish(self, at: str) -> None:
        with self._lock:
            self.finished_at = at

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "company_id": self.company_id,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "running": self.finished_at is None,
                "steps": [asdict(step) for step in self.steps],
            }


def plan(company_id: int, checks: Sequence[Check], started_at: str) -> Progress:
    """The screen before anything runs: every check waiting, in card order."""
    return Progress(company_id, started_at, [
        Step(c.check_id, c.title, c.card_order, c.version) for c in checks
    ])


def run_checks(
    conn: sqlite3.Connection,
    company_id: int,
    data_dir: str | Path,
    *,
    checks: Sequence[Check] | None = None,
    progress: Progress | None = None,
    now: Callable[[], str] = now_ist,
    clock: Callable[[], datetime] = lambda: datetime.now(IST),
    nse: SimpleNamespace | None = None,
    nse_missing: str | None = None,
    nse_cli: Any = None,
) -> Progress:
    """Run `checks` (every registered one by default) for the company, in card order."""
    checks = list(registered().values()) if checks is None else list(checks)
    progress = progress or plan(company_id, checks, now())
    shared: dict[str, Any] = {}
    for check, step in zip(checks, progress.steps):
        started = now()
        progress.update(step, state="running", started_at=started, doing="starting")
        ctx = Context(conn, company_id, Path(data_dir), now, clock,
                      say=lambda words, step=step: progress.update(step, doing=words),
                      nse=nse, nse_missing=nse_missing, nse_cli=nse_cli, shared=shared)
        try:
            ensure_definition(conn, check)
            finished = check.run(ctx)
            if finished.status not in RUN_STATUSES:
                raise ValueError(f"{check.check_id} ended with an unknown status {finished.status!r}")
        except Exception as exc:  # noqa: BLE001 - a check that breaks is a failed run, in words
            conn.rollback()  # whatever it left uncommitted is not written with its run
            finished = Finished("failed", "The check stopped with an error.", f"{type(exc).__name__}: {exc}")
        refused = finished.nse_refused or ctx.nse_refused
        if refused and nse is not None:
            # The first refusal stops every fetch, this run's later checks' too.
            nse, nse_cli = None, None
            nse_missing = f"NSE refused a request earlier in this run ({refused}), so it is not asked again until the next run"
        outcome = finished.outcome
        if outcome is None:
            outcome = save_run(conn, RunSpec(
                company_id=company_id, check_id=check.check_id, version=check.version, origin=ORIGIN,
                started_at=started, status=finished.status, reason=finished.reason,
                finished_at=now(), params=check.params,
            ), [])
        progress.update(
            step, state=finished.status, doing=None, said=finished.said, reason=finished.reason,
            run_id=outcome.run_id, added=outcome.added, overwritten=outcome.overwritten,
            kept=outcome.kept, finished_at=now(),
        )
    progress.finish(now())
    return progress


def ensure_definition(conn: sqlite3.Connection, check: Check) -> None:
    """The check's version in `check_def` (a definition, not an answer)."""
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO check_def (check_id, version, title, card_order, params)"
            " VALUES (?,?,?,?,?)",
            (check.check_id, check.version, check.title, check.card_order, check.params),
        )
