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

from tipcheckmarket import WINDOWS, Average, Missing
from tipcheckstore.save import Answer, Measure, RunSpec, save_run
from upstoxday import NIFTYBEES_NAME, company_instrument, last_finished_session

from ..benchmarks import Benchmarks, Gap, split_since
from ..runner import ORIGIN, Context, Finished

CHECK_ID = "vs_market"
VERSION = "1.0.0"
SINCE = "2018-01-01"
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


def measure(name: str, value: float | Gap) -> Measure:
    return Measure(name, status=value.status, reason=value.reason) if isinstance(value, Gap) else Measure(name, value)


def less(stock: float | Gap, other: float | Gap) -> float | Gap:
    """The stock less what it is read against, in points; either one's gap is the difference's."""
    return stock if isinstance(stock, Gap) else other if isinstance(other, Gap) else stock - other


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
        conn, started = ctx.conn, ctx.now()
        if company_instrument(conn, ctx.company_id) is None:
            return Finished("cant_run", "The store has no current ISIN for this company, so it can hold no prices to read.",
                            "the store has no current ISIN for this company")
        releases = self._releases(ctx)
        if not releases:
            return Finished("cant_run", "No results filing since 2018 is listed for this company in this store, so there is "
                            "no release to follow.", "no results filing since 2018 is listed for this company")
        through = last_finished_session(ctx.clock()).isoformat()
        ctx.say("Reading the prices held for the company, the Nifty, its sector and the market")
        marks = Benchmarks.read(conn, ctx.company_id, ctx.data_dir, through=through, now=started)
        try:
            return self._cannot(ctx, marks, through) or self._run(ctx, marks, releases, started)
        finally:
            marks.close()

    @staticmethod
    def _releases(ctx: Context) -> list[sqlite3.Row]:
        """The company's releases since 2018, oldest first. Where a revision was filed later, the first
        filing is the release: the price answered that one."""
        rows = ctx.conn.execute(
            "SELECT filing_id, period_end, basis, broadcast_at FROM filing WHERE company_id = ? AND kind = 'results'"
            " AND basis IS NOT NULL AND period_end >= ?"
            " ORDER BY period_end, basis, broadcast_at IS NULL, broadcast_at, filing_id", (ctx.company_id, SINCE)).fetchall()
        first: dict[tuple[str, str], sqlite3.Row] = {}
        for row in rows:
            first.setdefault((row["period_end"], row["basis"]), row)
        return list(first.values())

    @staticmethod
    def _cannot(ctx: Context, marks: Benchmarks, through: str) -> Finished | None:
        if marks.stock is None:
            return Finished("cant_run", "No day prices are held for this company. Sign in to Upstox, pull its prices, and run this again.",
                            "no day prices are held for this company")
        split = split_since(ctx.conn, ctx.company_id, marks.stock.fetched_at, through)
        if split:
            return Finished(
                "cant_run",
                f"A {split['kind']} went ex on {split['ex_date']}, after these prices were pulled, so they are on "
                "the old share count. Pull the prices again, then run this.",
                f"a {split['kind']} went ex on {split['ex_date']}, after the last price pull")
        if marks.nifty is None:
            return Finished("cant_run", f"No day prices are held for {NIFTYBEES_NAME}, so there is no market to read this company against. "
                            "Sign in to Upstox, pull the prices, and run this again.",
                            f"no day prices are held for {NIFTYBEES_NAME}")
        return None

    def _run(self, ctx: Context, marks: Benchmarks, releases: Sequence[sqlite3.Row], started: str) -> Finished:
        conn = ctx.conn
        ctx.say(f"Following the price after {len(releases)} results")
        answers = [release_answer(ctx.company_id, filing, marks) for filing in releases]
        measured = self._measured_by_a_study(ctx)
        left = [a for a in answers if a.status != "ok" and a.subject in measured]
        answers = [a for a in answers if a not in left]

        missing = []
        if left:
            kept = f"{len(left)} release{'' if len(left) == 1 else 's'} keep{'s' if len(left) == 1 else ''} the studies' answer"
            missing.append(f"{kept}, because {left[0].reason}")
        if isinstance(marks.market, Missing):
            missing.append(f"the average and the median stock are not available: {marks.market.reason}")
        if isinstance(marks.sector, Gap) and marks.sector_name:
            missing.append(marks.sector.reason)
        status, reason = ("partial", "; ".join(missing)) if missing else ("done", None)

        self._define(conn)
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

    @staticmethod
    def _measured_by_a_study(ctx: Context) -> set[str]:
        return {row["subject"] for row in ctx.conn.execute(
            "SELECT r.subject FROM result r JOIN check_run c USING (run_id)"
            " WHERE r.company_id = ? AND r.check_id = ? AND r.status = 'ok' AND c.origin = 'study_import'",
            (ctx.company_id, CHECK_ID))}

    @staticmethod
    def _define(conn: sqlite3.Connection) -> None:
        """The measures this check adds to the studies' (names, not answers)."""
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO measure_def (name, label, unit, check_id, description) VALUES (?,?,?,?,?)",
                [(name, label, unit, CHECK_ID, words) for name, label, unit, words in NEW_MEASURES])


CHECK = VsMarket()
