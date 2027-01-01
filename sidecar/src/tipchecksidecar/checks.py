"""Running the checks for a company, on a thread of its own, and how far it has got.

`POST /companies/<id>/checks/run` starts `tipcheckchecks.run_checks` for the company and answers at
once; `GET /companies/<id>/checks` answers what is registered, how far the company's latest run got
(`Progress.snapshot`), and each check's latest run in the store. One run at a time in the sidecar:
a check may ask NSE, and nsefilings' pacing is host-wide anyway, so a second run would only queue.

The run writes answers through the libraries (`tipcheckxbrl`, `tipcheckstore.save_run`) on a
writing connection of its own; the sidecar's read routes stay `query_only`. What it fetches lands in
the data folder beside the store, `raw/nse/results-xbrl/`, as `tipcheck-xbrl fetch` puts it.

NSE is asked only through nsefilings, trader-essence's `libraries/nsefilings`, given as `--nsefilings`
(or `TIPCHECK_NSEFILINGS`). Without it a run reads what is already in the data folder, and each
check says which files it could not fetch and why.
"""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from tipcheckchecks import plan, registered, run_checks
from tipcheckchecks.runner import IST, Progress, now_ist
from tipcheckstore import connect

NO_NSEFILINGS = "NSE's fetcher (nsefilings) is not set up for this TipCheck"


class ChecksBusy(Exception):
    """A run of the checks is already going: its company is the message."""


class CheckRuns:
    def __init__(
        self,
        db: Path,
        nsefilings: Path | None = None,
        *,
        nse: SimpleNamespace | None = None,
        nse_cli: Any = None,
        now: Callable[[], str] = now_ist,
        clock: Callable[[], datetime] = lambda: datetime.now(IST),
        log: Callable[[str], None] = lambda line: None,
    ) -> None:
        self.db, self.nsefilings = db, nsefilings
        self._nse, self._nse_cli, self.now, self.clock, self.log = nse, nse_cli, now, clock, log
        self._lock = threading.Lock()
        self._runs: dict[int, Progress] = {}
        self._running: int | None = None

    def registered(self) -> list[dict[str, Any]]:
        return [
            {"check_id": c.check_id, "title": c.title, "card_order": c.card_order, "version": c.version}
            for c in registered().values()
        ]

    def progress(self, company_id: int) -> dict[str, Any] | None:
        with self._lock:
            run = self._runs.get(company_id)
        return None if run is None else run.snapshot()

    def start(self, company_id: int) -> dict[str, Any]:
        checks = list(registered().values())
        with self._lock:
            if self._running is not None:
                raise ChecksBusy(str(self._running))
            self._running = company_id
            progress = self._runs[company_id] = plan(company_id, checks, self.now())
        threading.Thread(target=self._run, args=(company_id, checks, progress),
                         name=f"checks-{company_id}", daemon=True).start()
        return progress.snapshot()

    def _run(self, company_id: int, checks, progress: Progress) -> None:
        conn = None
        try:
            nse, missing = self._fetcher()
            conn = connect(self.db)
            run_checks(conn, company_id, self.db.parent, checks=checks, progress=progress,
                       now=self.now, clock=self.clock, nse=nse, nse_missing=missing, nse_cli=self._nse_cli)
        except Exception as exc:  # noqa: BLE001 - the screen is told, in words, rather than left waiting
            for step in progress.steps:
                if step.state in ("waiting", "running"):
                    progress.update(step, state="failed", doing=None,
                                    said="The run stopped before this check finished.",
                                    reason=f"{type(exc).__name__}: {exc}")
            progress.finish(self.now())
        finally:
            if conn is not None:
                conn.close()
            with self._lock:
                self._running = None
            states = ", ".join(f"{s.check_id} {s.state}" for s in progress.steps)
            self.log(f"checks for company {company_id}: {states}")

    def _fetcher(self) -> tuple[SimpleNamespace | None, str | None]:
        if self._nse is not None:
            return self._nse, None
        if self.nsefilings is None:
            return None, NO_NSEFILINGS
        from tipcheckxbrl.fetch import load_nsefilings

        try:
            return load_nsefilings(self.nsefilings), None
        except Exception as exc:  # noqa: BLE001 - a broken path is a fact to show, not a crash
            return None, f"{NO_NSEFILINGS}: {self.nsefilings} did not load ({type(exc).__name__})"
