"""Card 7, the balance sheet, live for the company the user picks.

1. **Fetch.** The same results XBRL files results quality reads, from 2017 on, through `..xbrlfetch`:
   a run fetches them once, whichever check asks first, so after results quality this asks NSE for
   nothing. 2017 is fetched because a 2018 balance sheet is read against the one a year before.
2. **Step 5**, the balance sheet: `tipcheckxbrl.run.recompute_company` for `balance_sheet` alone,
   with `tipcheckxbrl.method.balance_sheet` unchanged. Each release since 2018 is read off the latest
   March or September filing on its basis (the half-years, which carry one) and that filing a year
   earlier: borrowings over equity and its change, goodwill over assets, operating cash flow over
   profit, free cash flow and the receivables gap. One answer per release, saved through `save_run`
   as the app's: `origin = app`, version `VERSION`, one `check_run`.

A release whose own file, or whose balance-sheet filing, is not on this computer yet is not written,
so whatever answer it had stays current, and the run is `partial` with the count and why. A measure
the filings cannot give says which kind of not-there it is: the year-earlier balance sheet not
fetched yet (`unavailable`), not filed or not in NSE's archive (`not_in_filing`). A bank's, an NBFC's
or an insurer's balance sheet is not read this way (Phase 1 screen 19, state c): each release is
written with every measure `not_applicable` and why, and the run says so.

Nothing here computes a figure of its own: step 5 is that library's method, unchanged.
"""

from __future__ import annotations

import json

from tipcheckxbrl import method
from tipcheckxbrl.run import BALANCE_SHEET_VERSION, Label, recompute_company

from ..runner import ORIGIN, Context, Finished
from ..xbrlfetch import FETCH_SINCE, fetch_missing

CHECK_ID = "balance_sheet"
VERSION = "1.0.0"
"""The app's own version: step 5's balance sheet (`BALANCE_SHEET_VERSION`), for releases from 2018."""
SINCE = "2018-01-01"

PARAMS = json.dumps(
    {"since": SINCE, "fetch_since": FETCH_SINCE, "step5": {"method": BALANCE_SHEET_VERSION, **method.PARAMS}},
    sort_keys=True,
    separators=(",", ":"),
)


class BalanceSheet:
    check_id = CHECK_ID
    version = VERSION
    title = "Borrowings, cash and receivables"
    card_order = 7
    params = PARAMS

    def run(self, ctx: Context) -> Finished:
        conn = ctx.conn
        latest = conn.execute(
            "SELECT xbrl_format FROM filing WHERE company_id = ? AND kind = 'results' AND basis IS NOT NULL"
            " AND period_end >= ? ORDER BY period_end DESC, filing_id DESC LIMIT 1",
            (ctx.company_id, SINCE),
        ).fetchone()
        if latest is None:
            return Finished(
                "cant_run",
                "No results filing since 2018 is listed for this company in this store, so there is "
                "no balance sheet to fetch or read.",
                "no results filing since 2018 is listed for this company; finding a company's filings "
                "on NSE is not part of this version",
            )

        fetched, refused = fetch_missing(ctx)

        ctx.say("Reading each release's balance sheet and cash flow from the filings (step 5)")
        report = recompute_company(
            conn, ctx.company_id, ctx.data_dir, now=ctx.now, checks=(CHECK_ID,),
            label=Label(origin=ORIGIN, study_id=None, versions={CHECK_ID: VERSION}), since=SINCE,
        )
        outcome = report.outcomes[CHECK_ID]
        answered, skipped = report.answered[CHECK_ID], report.not_answered[CHECK_ID]
        status, reason = "done", None
        if outcome is not None and outcome.run_id is not None:
            row = conn.execute("SELECT status, reason FROM check_run WHERE run_id = ?", (outcome.run_id,)).fetchone()
            status, reason = row["status"], row["reason"]
        said = [f"{answered} of {answered + len(skipped)} releases since 2018 read."]
        not_read = method.NOT_READ.get(latest["xbrl_format"] or "")
        if not_read:
            said.append(f"No figure is worked out: {not_read}; each release says so.")
        if outcome is not None and outcome.run_id is None:
            said.append("Nothing new since the last run.")
        if skipped:  # which, and why, is the run's reason: said once, not twice
            said.append(f"{len(skipped)} were not.")
        if fetched:
            said.append(fetched)
        return Finished(status, " ".join(said), reason, outcome, nse_refused=refused)


CHECK = BalanceSheet()
