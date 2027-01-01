"""Card 1, results quality, live for the company the user picks.

1. **Fetch.** The company's results XBRL files that the store lists and this computer does not hold
   yet, from 2017 on, are asked for through `tipcheckxbrl.fetch` and so through nsefilings: its
   pacing, the host's quiet hours (08:00-16:30 IST on a weekday) and its stop at NSE's first
   refusal. The answers are from 2018 (Phase 1 call 5); 2017 is fetched too because a 2018 quarter is
   read against the same quarter a year before, and against the quarter six months before.
2. **Step 1**, results direction: `tipcheckrecompute.direction.compute_company`, over the profit,
   revenue and EPS the store holds for every one of the company's results filings, and the length
   the store settled for each (`docs/store.md`, `period_length_from_filing/1`).
3. **Step 5**, the signs underneath the headline: `tipcheckxbrl.run.recompute_company`, reading the
   files, for `results_quality` alone. It merges step 1's part into one answer per release, as it
   does for the recompute, and saves them through `save_run` as the app's: `origin = app`, version
   `VERSION`, one `check_run`.

A release step 1 cannot judge (a half-year filing, no earlier quarter to compare with) is written
with why, and no direction; step 5 then reads no sign against a headline it does not have. A
release whose file, or an earlier filing it needs, is not on this computer yet is not written, so
whatever answer it had stays current, and the run is `partial` with the count and why.

Nothing here computes a figure of its own: step 1 and step 5 are those libraries' methods, unchanged.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import PurePosixPath

from tipcheckrecompute import answers as step1_answers
from tipcheckrecompute.direction import compute_company
from tipcheckrecompute.financials import NO_FILE_XBRL, FinancialsRow
from tipcheckxbrl import fetch as fetching
from tipcheckxbrl import method
from tipcheckxbrl.run import Label, Step1Part, recompute_company

from ..runner import ORIGIN, Context, Finished

CHECK_ID = "results_quality"
VERSION = "1.0.0"
"""The app's own version: step 1 (`recompute-v3v4/3`) and step 5's signs, for releases from 2018."""
SINCE = "2018-01-01"
FETCH_SINCE = "2017-01-01"
SYMBOL = "company"  # one key for every row of the company, whatever symbol it filed under

PARAMS = json.dumps(
    {
        "since": SINCE,
        "fetch_since": FETCH_SINCE,
        "step1": {"method": step1_answers.VERSION, **json.loads(step1_answers.PARAMS)},
        "step5": {"method": "recompute-v3v4/2", **method.PARAMS},
    },
    sort_keys=True,
    separators=(",", ":"),
)


class StoreStep1:
    """Step 1 for one company, from the figures the store holds: `tipcheckxbrl.run.Step1`.

    Each results filing is one row in the shape `direction.compute_company` takes. A filing settled
    as a half-year (or a year) brings its year-to-date figures, so the method names it for what it
    is; one whose length is not settled is left out, because the store holds its figures back and
    step 5 reads it as held back before it asks step 1."""

    params = {"step1": f"results direction ({step1_answers.VERSION}) over the figures in the store"}

    def __init__(self, conn: sqlite3.Connection, company_id: int):
        rows: dict[tuple[str, str], tuple[int, FinancialsRow, int | None]] = {}
        for filing in conn.execute(
            "SELECT f.filing_id, f.period_end, f.period_months, f.basis, s.outcome, s.locator, s.detail"
            "  FROM filing f JOIN source s USING (source_id)"
            " WHERE f.company_id = ? AND f.kind = 'results' AND f.basis IS NOT NULL"
            " ORDER BY f.period_end, f.basis, f.filing_id",
            (company_id,),
        ):
            facts = {
                (r["concept"], r["context"]): r
                for r in conn.execute(
                    "SELECT concept, context, value, status FROM filing_fact WHERE filing_id = ?",
                    (filing["filing_id"],),
                )
            }
            if any(fact["status"] == "held_back" for fact in facts.values()):
                continue
            months = filing["period_months"]
            context = "ytd" if months in (6, 12) else "quarter"

            def figure(concept: str) -> float | None:
                fact = facts.get((concept, context))
                return fact["value"] if fact is not None and fact["status"] == "ok" else None

            has_file = filing["outcome"] == "content"
            # A revision sits beside the original (raw layers are append-only); the newest is read,
            # as step 5 reads it.
            rows[(filing["period_end"], filing["basis"])] = (filing["filing_id"], FinancialsRow(
                symbol=SYMBOL, source="store", period_end=date.fromisoformat(filing["period_end"]),
                basis=filing["basis"], kind="", audited="", broadcast="",
                xbrl=(filing["detail"] or filing["locator"]) if has_file else NO_FILE_XBRL,
                file=PurePosixPath(filing["locator"]).name if has_file else "",
                eps=figure("eps"), revenue=figure("revenue"), profit=figure("profit"),
                board="", quarter_context=None,
            ), months)
        filing_ids = {(row.period_end, row.basis): filing_id for filing_id, row, _ in rows.values()}
        not_quarters = {
            (SYMBOL, row.basis, row.period_end): months
            for _, row, months in rows.values()
            if row.has_data and months != 3
        }
        self._parts: dict[tuple[str, str], Step1Part] = {}
        for result in compute_company([row for _, row, _ in rows.values()], {}, not_quarters):
            key = (result.row.period_end.isoformat(), result.row.basis)
            filing_id = filing_ids[(result.row.period_end, result.row.basis)]
            if result.ok:
                base = result.base_row
                answer = step1_answers.build_answer(
                    company_id, filing_id, filing_ids[(base.period_end, base.basis)], result)
                self._parts[key] = Step1Part(result.direction, answer.measures, answer.inputs, code=answer.code)
            else:
                answer = step1_answers.build_unanswered(company_id, filing_id, result)
                self._parts[key] = Step1Part(None, (), answer.inputs, status=answer.status, reason=answer.reason)

    def part(self, conn: sqlite3.Connection, company_id: int, period_end: str, basis: str) -> Step1Part | None:
        return self._parts.get((period_end, basis))


class ResultsQuality:
    check_id = CHECK_ID
    version = VERSION
    title = "How good the latest quarter really is"
    card_order = 1
    params = PARAMS

    def run(self, ctx: Context) -> Finished:
        conn = ctx.conn
        listed = conn.execute(
            "SELECT count(*) FROM filing WHERE company_id = ? AND kind = 'results' AND basis IS NOT NULL"
            " AND period_end >= ?",
            (ctx.company_id, SINCE),
        ).fetchone()[0]
        if not listed:
            return Finished(
                "cant_run",
                "No results filing since 2018 is listed for this company in this store, so there is "
                "nothing to fetch or read.",
                "no results filing since 2018 is listed for this company; finding a company's filings "
                "on NSE is not part of this version",
            )

        fetched = self._fetch(ctx)

        ctx.say("Working out each quarter's direction (step 1) from the figures in the store")
        step1 = StoreStep1(conn, ctx.company_id)
        ctx.say("Reading the signs under each quarter's headline from the filings (step 5)")
        report = recompute_company(
            conn, ctx.company_id, ctx.data_dir, step1=step1, now=ctx.now, checks=(CHECK_ID,),
            label=Label(origin=ORIGIN, study_id=None, versions={CHECK_ID: VERSION}), since=SINCE,
        )
        outcome = report.outcomes[CHECK_ID]
        answered, skipped = report.answered[CHECK_ID], report.not_answered[CHECK_ID]
        status, reason = "done", None
        if outcome is not None and outcome.run_id is not None:
            row = conn.execute("SELECT status, reason FROM check_run WHERE run_id = ?", (outcome.run_id,)).fetchone()
            status, reason = row["status"], row["reason"]
        said = [f"{answered} of {answered + len(skipped)} quarters since 2018 read."]
        if outcome is not None and outcome.run_id is None:
            said.append("Nothing new since the last run.")
        if skipped:
            said.append(f"{len(skipped)} not: {_why(skipped)}.")
        if fetched:
            said.append(fetched)
        return Finished(status, " ".join(said), reason, outcome)

    def _fetch(self, ctx: Context) -> str | None:
        """Ask NSE for what is missing; the words for the screen when something stopped it."""
        files = fetching.wanted(ctx.conn, ctx.data_dir, ctx.symbols(), since=FETCH_SINCE)
        if not files:
            return None
        if ctx.nse is None:
            return (f"{len(files)} filings are not on this computer and were not fetched: "
                    f"{ctx.nse_missing or 'NSE is not asked from here'}.")
        ctx.say(f"Fetching {len(files)} results filings from NSE's archive, one every 1.5 s or more")
        done = [0]

        def log(line: str) -> None:
            done[0] += 0 if line.startswith("STOP") else 1
            ctx.say(f"Fetching results filings from NSE's archive: {done[0]} of {len(files)}")

        fetch = fetching.fetch(ctx.conn, ctx.data_dir, files, ctx.nse, cli=ctx.nse_cli,
                               now=ctx.now, clock=ctx.clock, log=log)
        if fetch.refused:
            return (f"NSE refused a request, so the fetch stopped there, as it always does at the "
                    f"first refusal ({fetch.refused}); {len(fetch.fetched)} of {len(files)} were fetched.")
        if fetch.stopped:
            return (f"{len(files) - len(fetch.fetched)} filings were not fetched: {fetch.stopped}. "
                    "What is already on this computer was read.")
        words = [f"{len(fetch.fetched)} of {len(files)} filings fetched from NSE."]
        if fetch.absent:
            words.append(f"{len(fetch.absent)} are not in NSE's archive (404).")
        if fetch.failed:
            words.append(f"{len(fetch.failed)} could not be fetched this time; the next run asks again.")
        return " ".join(words)


def _why(skipped: list[tuple[str, str]]) -> str:
    counts: dict[str, int] = {}
    for _, why in skipped:
        counts[why] = counts.get(why, 0) + 1
    return "; ".join(f"{n} {why}" for why, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


CHECK = ResultsQuality()
