"""Card 2, how price took past results, live for the company the user picks: what the stock did on the
first session that could answer each of its results, and whether that was with the results or against them.

Each results release since 2018 is one answer, `release/<period end>/<basis>`, as the studies' are, and
the rule is the studies' own:

- the **first session** is the day's own for a release before 15:30 IST, and the next one after that, on
  a weekend or on a holiday. A short special session (`SHORT_SESSIONS`) is folded into the session after
  it, so the **reaction session** is then that one;
- the **move** is the reaction session's close against the last close before the release;
- against the direction the store's results-quality answer gives the release: 2% or more with it is
  `followed`, 2% or more the other way is `opposed`, under 2% is `ignored`. Results that were flat, or
  that nothing judges, get no such word: the move stands, with why it is not judged.

Beside the move, over the very same days, stand the Nifty (NIFTYBEES), the sector's NSE index, and the
average and the median stock. Those two are worked out for one session, so a reaction that runs over a
folded session, or from a last close more than a session before, has none and says so.

Nothing is fetched, and a number is never written over with a gap: see `vs_market`, which this follows.
What the studies also stored and these prices cannot give (India VIX, the market's breadth and its gate)
stays with their answers, in the history.
"""

from __future__ import annotations

import json
import sqlite3
from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from tipcheckmarket import Average
from tipcheckstore.save import Answer, Measure, RunSpec, save_run
from upstoxday import last_finished_session

from ..benchmarks import Benchmarks, Closes, Gap
from ..releases import (
    SINCE, define, less, measure, no_answer, parts_missing, prices_missing, releases_since_2018, without_gaps_over_studies,
)
from ..runner import IST, ORIGIN, Context, Finished

CHECK_ID = "price_reaction"
VERSION = "1.0.0"

# The studies' own thresholds, in percent.
MOVED = 2.0
MARKET_MOVED, SECTOR_MOVED = 0.5, 1.0

ONE_SESSION = (1,)
FOLLOWED_FOR = 5
RUN_UPS = (10, 20, 60)

SHORT_SESSIONS = {
    "2018-11-07", "2019-10-27", "2020-11-14", "2021-11-04", "2022-10-24", "2023-11-12", "2024-11-01",
    "2025-10-21", "2026-11-08",  # Diwali's Muhurat hour
    "2024-03-02", "2024-05-18",  # NSE's disaster-recovery drills
}
"""The special sessions since 2018 that ran for an hour or two: each traded under a quarter of a usual
day's value. A full session on a weekend (a Budget day, 20 January 2024) is a session like any other.
NSE announces each year's Muhurat session: until its date is added here, it is read as a full one."""

PARAMS = json.dumps(
    {"since": SINCE, "reaction_band_pct": MOVED, "market_band_pct": MARKET_MOVED, "sector_band_pct": SECTOR_MOVED,
     "read": "close of the reaction session against the last close before the release",
     "direction": "the stored results-quality answer", "short_sessions": "folded into the next session",
     "benchmark": "NIFTYBEES", "sector": "NSE sector index", "average": "average-stock/1"},
    sort_keys=True, separators=(",", ":"),
)

# The studies' sector was the plain average of its stocks. This is NSE's index, so it has names of its own.
NEW_MEASURES = [
    ("results_direction", "The results it is judged against", "text", "Profit up, flat or down, by the stored results-quality answer"),
    ("last_close_before", "Last close before the release", "text", "The session the move is measured from"),
    ("sector_index_move", "The sector's index on the reaction session", "pct", "NSE's index of the company's sector"),
    ("excess_vs_sector_index", "Move against the sector's index", "pct", None),
    ("average_move", "The average stock on the reaction session", "pct", "Every NSE share, each counted the same"),
    ("excess_vs_average", "Move against the average stock", "pct", None),
    ("median_move", "The median stock on the reaction session", "pct", "The stock in the middle: half did better, half worse"),
    ("excess_vs_median", "Move against the median stock", "pct", None),
    ("average_stocks", "Stocks averaged on the reaction session", "count", None),
    ("average_unexplained", "Left out of the average: a price jump NSE's lists do not explain", "count", None),
    ("average_under_1", "Left out of the average: under 1 rupee the session before", "count", None),
    ("reaction_sector_index", "The sector's index", "text", "NSE's index of the sector the store holds for the company"),
]


@dataclass(frozen=True)
class Window:
    """The days a release's move is measured over, all of them sessions the stock traded on."""

    before: str  # the last close before the release
    first: str  # the first session that could answer it
    session: str  # the one the reaction is read on: `first`, unless that was a short one


@dataclass(frozen=True)
class Direction:
    """What a release is judged against: up or down, or neither and why."""

    way: str | None
    stored: str | None  # the results-quality answer's own word
    why_not: str | None
    result_id: int | None


def reaction_window(marks: Benchmarks, released_at: str | None) -> Window | Gap:
    first = marks.buying_day(released_at)  # the first session the stock traded on once the release was out
    if isinstance(first, Gap):
        return first
    assert marks.stock is not None
    days = marks.stock.days
    at = bisect_left(days, first)
    if at == 0:
        return Gap("before_price_history", f"the prices held for this company start on {first}, with no close before this release")
    on = at
    while days[on] in SHORT_SESSIONS:
        on += 1
        if on == len(days):
            return Gap("too_recent", f"{days[-1]} was a short session, and the one after it is not in yet")
    return Window(days[at - 1], first, days[on])


def direction_of(conn: sqlite3.Connection, company_id: int, subject: str) -> Direction:
    """The direction of the release's results, from the store's current results-quality answer."""
    row = conn.execute(
        "SELECT result_id, code, status, reason FROM result WHERE company_id = ? AND check_id = 'results_quality' AND subject = ?",
        (company_id, subject)).fetchone()
    if row is None:
        return Direction(None, None, "no results-quality answer is stored for this release, so its direction is not known", None)
    code = row["code"] if row["status"] == "ok" else None
    if code in ("up", "down"):
        return Direction(code, code, None, row["result_id"])
    if code == "flat":
        return Direction(None, code, "profit was about the same, so there is no direction for the price to follow", row["result_id"])
    return Direction(None, None, f"results quality did not judge these results{': ' + row['reason'] if row['reason'] else ''}", row["result_id"])


def read_reaction(way: str | None, move: float) -> str | None:
    """`followed`, `ignored` or `opposed`; None for results with no direction."""
    if way is None:
        return None
    if abs(move) < MOVED:
        return "ignored"
    return "followed" if (move > 0) == (way == "up") else "opposed"


def beside_results(move: float | Gap, direction: Direction, band: float) -> str | Gap:
    """Whether the market or the sector moved with the results that day, in the studies' words."""
    if isinstance(move, Gap):
        return move
    if direction.way is None:
        return Gap("not_applicable", str(direction.why_not))
    if abs(move) < band:
        return "flat"
    return "with the results" if (move > 0) == (direction.way == "up") else "against the results"


def market_move(marks: Benchmarks, window: Window) -> Average | Gap:
    """The average and the median stock over the reaction, when that is one session."""
    sessions = bisect_left(marks.sessions, window.session) - bisect_left(marks.sessions, window.before)
    if sessions != 1:
        return Gap("not_computed", f"this reaction runs over {sessions} sessions, from {window.before} to {window.session}, "
                                   "and the average stock is worked out for one")
    return marks.market_over(window.before, window.session, 1)


def around(stock: Closes, marks: Benchmarks, window: Window, released_at: str) -> dict[str, float | Gap]:
    """The stock's own moves about the release, each where the prices allow."""
    days, before = stock.days, bisect_left(stock.days, window.before)

    def move(start: int, end: int) -> float:
        return 100 * (stock.closes[days[end]] / stock.closes[days[start]] - 1)

    found: dict[str, float | Gap] = {}
    opened = stock.opens[window.first]
    found["gap"] = (100 * (opened / stock.closes[window.before] - 1) if opened
                    else Gap("unavailable", f"the prices held have no opening price on {window.first}"))
    on = bisect_left(days, window.session)
    released_on = datetime.fromisoformat(released_at).astimezone(IST).date().isoformat()
    eve = bisect_left(days, released_on) - 1  # the last close before the day of the release, not before its hour
    found["reaction_2session"] = move(eve, on) if eve >= 0 else Gap("before_price_history", f"the prices held for this company start on {days[0]}")
    last = on + FOLLOWED_FOR - 1
    if last < len(days):
        found["reaction_5session"] = move(before, last)
    else:
        seen = len(marks.sessions) - bisect_left(marks.sessions, window.session)
        found["reaction_5session"] = (
            marks.stopped() if seen >= FOLLOWED_FOR and marks.sessions[-1] > days[-1]
            else Gap("too_recent", f"needs {FOLLOWED_FOR} sessions from {window.session}, and {len(days) - on} are in"))
    for sessions in RUN_UPS:
        found[f"runup{sessions}"] = (move(before - sessions, before) if before >= sessions else Gap(
            "before_price_history", f"needs {sessions} sessions before {window.before}, and the prices held start on {days[0]}"))
    return found


def release_answer(conn: sqlite3.Connection, company_id: int, filing: sqlite3.Row, marks: Benchmarks) -> Answer:
    subject, released_at = f"release/{filing['period_end']}/{filing['basis']}", filing["broadcast_at"]
    direction = direction_of(conn, company_id, subject)
    inputs = [("filing", filing["filing_id"]), *marks.inputs()]
    if direction.result_id is not None:
        inputs.append(("result", direction.result_id))
    measures = [Measure("released_at", text=released_at)] if released_at else []
    if direction.stored:
        measures.append(Measure("results_direction", text=direction.stored))
    if marks.sector_name:
        measures.append(Measure("reaction_sector_index", text=marks.sector_name))

    window = reaction_window(marks, released_at)
    if isinstance(window, Gap):
        return Answer(company_id, CHECK_ID, subject, filing["period_end"], status=window.status, reason=window.reason,
                      measures=[*measures, measure("reaction_return", window)], inputs=inputs)

    assert marks.stock is not None and marks.nifty is not None
    stock = marks.stock
    move = 100 * (stock.closes[window.session] / stock.closes[window.before] - 1)
    nifty, sector = marks.nifty.over(window.before, window.session), marks.sector_over(window.before, window.session)
    market = market_move(marks, window)
    average, median = (market, market) if isinstance(market, Gap) else (market.average, market.median)
    values: dict[str, float | str | Gap] = {
        "last_close_before": window.before, "first_session": window.first, "reaction_session": window.session,
        "reaction_return": move, **around(stock, marks, window, released_at),
        "market_move": nifty, "excess_vs_market": less(move, nifty),
        "market_vs_results": beside_results(nifty, direction, MARKET_MOVED),
        "sector_index_move": sector, "excess_vs_sector_index": less(move, sector),
        "sector_vs_results": beside_results(sector, direction, SECTOR_MOVED),
        "average_move": average, "excess_vs_average": less(move, average),
        "median_move": median, "excess_vs_median": less(move, median),
    }
    measures += [measure(name, value) for name, value in values.items()]
    if isinstance(market, Average):
        measures += [Measure("average_stocks", market.stocks), Measure("average_unexplained", market.unexplained),
                     Measure("average_under_1", market.under_one_rupee)]
    return Answer(company_id, CHECK_ID, subject, filing["period_end"], code=read_reaction(direction.way, move),
                  reason=direction.why_not, measures=measures, inputs=inputs)


def loses_a_judgement(answer: Answer, studied: sqlite3.Row) -> bool:
    """No move, or no direction to judge it by where a study had one. Flat results are an answer."""
    no_direction = all(m.name != "results_direction" for m in answer.measures)
    return no_answer(answer, studied) or (studied["code"] is not None and no_direction)


class PriceReaction:
    check_id = CHECK_ID
    version = VERSION
    title = "How price took past results"
    card_order = 2
    params = PARAMS

    def run(self, ctx: Context) -> Finished:
        started = ctx.now()
        releases = releases_since_2018(ctx)
        if isinstance(releases, Finished):
            return releases
        through = last_finished_session(ctx.clock()).isoformat()
        ctx.say("Reading the prices held for the company, the Nifty, its sector and the market")
        marks = Benchmarks.read(ctx.conn, ctx.company_id, ctx.data_dir, through=through, now=started, windows=ONE_SESSION)
        try:
            return prices_missing(ctx, marks, through) or self._run(ctx, marks, releases, started)
        finally:
            marks.close()

    def _run(self, ctx: Context, marks: Benchmarks, releases: Sequence[sqlite3.Row], started: str) -> Finished:
        conn = ctx.conn
        ctx.say(f"Reading how the price took {len(releases)} results")
        answers, kept = without_gaps_over_studies(
            ctx, CHECK_ID, [release_answer(conn, ctx.company_id, filing, marks) for filing in releases], loses_a_judgement)
        missing = [*([kept] if kept else []), *parts_missing(marks, ONE_SESSION)]
        status, reason = ("partial", "; ".join(missing)) if missing else ("done", None)

        define(conn, CHECK_ID, NEW_MEASURES)
        assert marks.stock is not None
        outcome = save_run(conn, RunSpec(
            company_id=ctx.company_id, check_id=CHECK_ID, version=VERSION, origin=ORIGIN, started_at=started,
            finished_at=ctx.now(), data_as_of=marks.stock.days[-1], params=PARAMS, status=status, reason=reason,
        ), answers)

        priced = [a for a in answers if a.status == "ok"]
        judged = sum(a.code is not None for a in priced)
        said = [f"{len(priced)} of {len(releases)} results since 2018 have a next session in the prices held to "
                f"{marks.stock.days[-1]}, and {judged} of those {'is' if judged == 1 else 'are'} judged."]
        if outcome.wrote == 0:
            said.append("Nothing new since the last run.")
        return Finished(status, " ".join(said), reason, outcome)


CHECK = PriceReaction()
