"""Card 5, against the market, live for the company the user picks: what the stock did after each of its
results, beside the Nifty, its sector's index, and the average and the median stock bought the same day.

Each results release since 2018 is one answer, `release/<period end>/<basis>`, as the studies' are. The
stock is bought at the close of the first session it traded on once the release was out, and held for
5, 10, 21, 42 and 63 sessions; the card reads 21, about a month, and 63, about a quarter. For a window
`w` the measures are

    fwd<w>_ret                     the stock
    fwd<w>_nb, fwd<w>_x_nb         the Nifty (NIFTYBEES), and the stock less it
    fwd<w>_sec, fwd<w>_x_sec       its sector's NSE index
    fwd<w>_avg, fwd<w>_x_avg       the average stock bought the same day
    fwd<w>_med, fwd<w>_x_med       the median stock

with `fwd<w>_end`, the window's last session, and how many stocks were averaged and left out. The first
five pairs of names are the studies' own. A window whose sessions are not all in is `too_recent`, and
any other gap carries its kind and why.

Nothing is fetched. New prices come from the Upstox refresh, which needs the sign-in, and the average
from a `market.sqlite` in the data folder; without that file the average and the median say so, and the
Nifty and the sector stand. Without the Nifty's prices, or the stock's own, the check does not run and
the stored answers stay. So does a study's answer for a release these prices cannot follow: a number
is never written over with a gap.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Sequence

from tipcheckmarket import Average
from tipcheckstore.save import Answer, Measure, RunSpec, save_run
from upstoxday import last_finished_session

from ..benchmarks import Benchmarks, Gap
from ..releases import (
    SINCE, define, less, measure, parts_missing, prices_missing, releases_since_2018, without_gaps_over_studies,
)
from ..runner import ORIGIN, Context, Finished

CHECK_ID = "vs_market"
VERSION = "1.0.0"
WINDOWS = (5, 10, 21, 42, 63)
MONTH, QUARTER = 21, 63
AGAINST = ("nb", "sec", "avg", "med")

PARAMS = json.dumps(
    {"since": SINCE, "windows": WINDOWS, "benchmark": "NIFTYBEES", "sector": "NSE sector index",
     "average": "average-stock/1", "bought": "close of the first session after the release"},
    sort_keys=True, separators=(",", ":"),
)

NEW_MEASURES = [
    row
    for w in WINDOWS
    for row in (
        (f"fwd{w}_avg", f"The average stock over {w} sessions", "pct", "Every NSE share bought the same day, each counted the same"),
        (f"fwd{w}_x_avg", f"Against the average stock over {w} sessions", "pct", None),
        (f"fwd{w}_med", f"The median stock over {w} sessions", "pct", "The stock in the middle: half did better, half worse"),
        (f"fwd{w}_x_med", f"Against the median stock over {w} sessions", "pct", None),
        (f"fwd{w}_avg_stocks", f"Stocks averaged over {w} sessions", "count", None),
        (f"fwd{w}_avg_unexplained", f"Left out over {w} sessions: a price jump NSE's lists do not explain", "count", None),
        (f"fwd{w}_avg_under_1", f"Left out over {w} sessions: under 1 rupee on the buying day", "count", None),
    )
] + [
    ("fwd_bought", "Bought at the close of", "text", "The first session the stock traded on once the release was out"),
    ("sector_index", "The sector's index", "text", "NSE's index of the sector the store holds for the company"),
]


def window_measures(marks: Benchmarks, bought: str | Gap, window: int) -> list[Measure]:
    """One window's measures. What can be measured is, even when the stock itself cannot."""
    sold = bought if isinstance(bought, Gap) else marks.last_day(bought, window)
    counts: list[Measure] = []
    if isinstance(sold, Gap):
        stock, beside = sold, dict.fromkeys(AGAINST, sold)
    else:
        assert isinstance(bought, str) and marks.nifty is not None
        stock = marks.stock_over(bought, sold)
        market = marks.market_over(bought, sold, window)
        beside = {
            "nb": marks.nifty.over(bought, sold), "sec": marks.sector_over(bought, sold),
            "avg": market if isinstance(market, Gap) else market.average,
            "med": market if isinstance(market, Gap) else market.median,
        }
        counts.append(Measure(f"fwd{window}_end", text=sold))
        if isinstance(market, Average):
            counts += [
                Measure(f"fwd{window}_avg_stocks", market.stocks),
                Measure(f"fwd{window}_avg_unexplained", market.unexplained),
                Measure(f"fwd{window}_avg_under_1", market.under_one_rupee),
            ]
    pairs = [(measure(f"fwd{window}_{k}", v), measure(f"fwd{window}_x_{k}", less(stock, v))) for k, v in beside.items()]
    return [measure(f"fwd{window}_ret", stock), *(m for pair in pairs for m in pair), *counts]


def release_answer(company_id: int, filing: sqlite3.Row, marks: Benchmarks) -> Answer:
    bought = marks.buying_day(filing["broadcast_at"])
    measures = [m for window in WINDOWS for m in window_measures(marks, bought, window)]
    if isinstance(bought, str):
        measures.append(Measure("fwd_bought", text=bought))
    if marks.sector_name:
        measures.append(Measure("sector_index", text=marks.sector_name))
    month = next(m for m in measures if m.name == f"fwd{MONTH}_ret")
    return Answer(
        company_id, CHECK_ID, f"release/{filing['period_end']}/{filing['basis']}", filing["period_end"],
        status=month.status, reason=month.reason, measures=measures,
        inputs=[("filing", filing["filing_id"]), *marks.inputs()],
    )


class VsMarket:
    check_id = CHECK_ID
    version = VERSION
    title = "How it has done against the market"
    card_order = 5
    params = PARAMS

    def run(self, ctx: Context) -> Finished:
        started = ctx.now()
        releases = releases_since_2018(ctx)
        if isinstance(releases, Finished):
            return releases
        through = last_finished_session(ctx.clock()).isoformat()
        ctx.say("Reading the prices held for the company, the Nifty, its sector and the market")
        marks = Benchmarks.read(ctx.conn, ctx.company_id, ctx.data_dir, through=through, now=started, windows=WINDOWS)
        try:
            return prices_missing(ctx, marks, through) or self._run(ctx, marks, releases, started)
        finally:
            marks.close()

    def _run(self, ctx: Context, marks: Benchmarks, releases: Sequence[sqlite3.Row], started: str) -> Finished:
        conn = ctx.conn
        ctx.say(f"Following the price after {len(releases)} results")
        answers, kept = without_gaps_over_studies(
            ctx, CHECK_ID, [release_answer(ctx.company_id, filing, marks) for filing in releases])
        missing = [*([kept] if kept else []), *parts_missing(marks, WINDOWS)]
        status, reason = ("partial", "; ".join(missing)) if missing else ("done", None)

        define(conn, CHECK_ID, NEW_MEASURES)
        assert marks.stock is not None
        outcome = save_run(conn, RunSpec(
            company_id=ctx.company_id, check_id=CHECK_ID, version=VERSION, origin=ORIGIN, started_at=started,
            finished_at=ctx.now(), data_as_of=marks.stock.days[-1], params=PARAMS, status=status, reason=reason,
        ), answers)

        def followed(window: int) -> int:
            return sum(m.name == f"fwd{window}_ret" and m.status == "ok" for a in answers for m in a.measures)

        said = [f"{followed(MONTH)} of {len(releases)} results since 2018 followed for a month and "
                f"{followed(QUARTER)} for three, in the prices held to {marks.stock.days[-1]}."]
        if outcome.wrote == 0:
            said.append("Nothing new since the last run.")
        return Finished(status, " ".join(said), reason, outcome)


CHECK = VsMarket()
