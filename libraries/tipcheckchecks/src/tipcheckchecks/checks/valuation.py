"""Card 6, the valuation, live for the company the user picks.

1. **Prices.** The close each release is struck on comes from the day prices already in the store
   (Upstox's, brought in by "Pull the data", which needs the sign-in). Nothing here asks Upstox: with
   no prices held for the company the run is `cant_run`, and the stored answers stay.
2. **Fetch.** The same results XBRL files results quality and the balance sheet read, from 2017 on,
   through `..xbrlfetch`: a run fetches them once, whichever check asks first. A 2018 release's
   trailing twelve months reach back into 2017.
3. **Step 5**, the valuation: `tipcheckxbrl.run.recompute_company` for `valuation` alone, with
   `tipcheckxbrl.method.valuation` unchanged. Each release since 2018 is priced on the last close
   before its calendar day, on the share count of the company's own shareholding filing
   (`tipcheckxbrl.shares`, `share_count_from_shp/1`, carried across any split or bonus to the date the
   close is adjusted to), over the four quarters to it and its balance-sheet filing: market value,
   P/E, P/E against its own earlier P/Es, P/B and EV/EBITDA. One answer per release, saved through
   `save_run` as the app's: `origin = app`, version `VERSION`, one `check_run`.

A release the prices held cannot price is not written, so whatever answer it had stays current, and
the run is `partial` with the count and why (Phase 1 screen 19): released before the first close held
(state j), or after the prices were last pulled; so is one whose share count fails its check against a
later filing (a split missing from the store, state f), or whose quarters or balance-sheet filing are
not on this computer yet. A bank's or an insurer's P/B and EV/EBITDA are `not_applicable` with why
(state c).

Nothing here computes a figure of its own: step 5 is that library's method, unchanged.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

from tipcheckxbrl import method
from tipcheckxbrl.method import Price
from tipcheckxbrl.prices import StorePrices
from tipcheckxbrl.run import VERSION as STEP5_VERSION, Label, recompute_company
from tipcheckxbrl.shares import RULE as SHARE_COUNT_RULE
from upstoxday import last_finished_session

from ..runner import ORIGIN, Context, Finished
from ..xbrlfetch import FETCH_SINCE, fetch_missing

CHECK_ID = "valuation"
VERSION = "1.0.0"
"""The app's own version: step 5's valuation (`recompute-v3v4/2`) on the day prices held, for releases from 2018."""
SINCE = "2018-01-01"

PARAMS = json.dumps(
    {
        "since": SINCE,
        "fetch_since": FETCH_SINCE,
        "prices": "the store's day bars, the last close before the release's calendar day",
        "share_count_rule": SHARE_COUNT_RULE,
        "step5": {"method": STEP5_VERSION, **method.PARAMS},
    },
    sort_keys=True,
    separators=(",", ":"),
)

NO_PRICES = "no day prices are held for this company"


def session_before(day: str) -> str:
    """The last weekday before `day`: the latest session a close before it can be on."""
    d = date.fromisoformat(day) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


class HeldPrices(StorePrices):
    """Step 5's closes from the store's day bars (`StorePrices`), less the ones they cannot vouch for.

    `StorePrices` takes the last close before the day, however old. Two of those are not the close
    before the release: one for a release before the first close held (there is none before it), and
    one for a release after the prices were last pulled (the sessions in between are not in). Each
    says so in `reason`, which the run reads for the release it was just asked about."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        super().__init__(conn)
        self.reason = StorePrices.reason

    def first(self, company_id: int) -> str | None:
        """The first session held for the company, on any of its ISINs' current series; None with none."""
        return self.conn.execute(
            "SELECT min(b.session_date) FROM company_alias a"
            "  JOIN price_series s ON s.instrument_key = 'NSE_EQ|' || a.value AND s.superseded_by IS NULL"
            "  JOIN price_bar b ON b.series_id = s.series_id"
            " WHERE a.company_id = ? AND a.kind = 'isin' AND s.interval = 'day' AND b.close IS NOT NULL",
            (company_id,),
        ).fetchone()[0]

    def close_before(self, company_id: int, day: str) -> Price | None:
        price = super().close_before(company_id, day)
        if price is None:
            first = self.first(company_id)
            self.reason = (f"released before the day prices held begin ({first}), so there is no close before it"
                           if first else StorePrices.reason)
            return None
        fetched_at = self.conn.execute(
            "SELECT fetched_at FROM price_series WHERE series_id = ?", (price.series_id,)).fetchone()[0]
        pulled = last_finished_session(datetime.fromisoformat(fetched_at)).isoformat()
        if pulled < session_before(day):
            self.reason = (f"released after the day prices held were pulled (to {pulled}), so the close before it "
                           "is not in: pull the prices again")
            return None
        return price


class Valuation:
    check_id = CHECK_ID
    version = VERSION
    title = "What it costs against what it earns"
    card_order = 6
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
                "no release to value.",
                "no results filing since 2018 is listed for this company; finding a company's filings "
                "on NSE is not part of this version",
            )
        prices = HeldPrices(conn)
        if prices.first(ctx.company_id) is None:
            return Finished(
                "cant_run",
                "No day prices are held for this company. Sign in to Upstox, pull its prices, and run this again.",
                NO_PRICES,
            )

        fetched, refused = fetch_missing(ctx)

        ctx.say("Pricing each release on the last close before it, on its shareholding filing's count (step 5)")
        report = recompute_company(
            conn, ctx.company_id, ctx.data_dir, prices=prices, now=ctx.now, checks=(CHECK_ID,),
            label=Label(origin=ORIGIN, study_id=None, versions={CHECK_ID: VERSION}), since=SINCE,
        )
        outcome = report.outcomes[CHECK_ID]
        answered, skipped = report.answered[CHECK_ID], report.not_answered[CHECK_ID]
        status, reason = "done", None
        if outcome is not None and outcome.run_id is not None:
            row = conn.execute("SELECT status, reason FROM check_run WHERE run_id = ?", (outcome.run_id,)).fetchone()
            status, reason = row["status"], row["reason"]
        said = [f"{answered} of {answered + len(skipped)} releases since 2018 valued."]
        if outcome is not None and outcome.run_id is None:
            said.append("Nothing new since the last run.")
        if skipped:  # which, and why, is the run's reason: said once, not twice
            said.append(f"{len(skipped)} were not.")
        if fetched:
            said.append(fetched)
        return Finished(status, " ".join(said), reason, outcome, nse_refused=refused)


CHECK = Valuation()
