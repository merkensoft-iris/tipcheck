"""Card 4, breakouts and base, live for the company the user picks, from the day bars the store holds.

The rule is the studies' own (`breakout-scan`, `breakout-long-history`), so the evidence pack's "26%
held" describes what this finds:

- **A base** ends the session before the one being read and is 15 to 60 sessions long. Its highest
  high is at most 12% above its lowest low, and its closes drift by at most 4% of their mean (the
  least-squares slope over its length). Of the lengths that fit, the **longest** is the base.
- **A breakout** is a close above the base's top, the close before being at or under it, in a stock
  whose median traded value over the 50 sessions before (at least 30 of them there) is Rs 10 crore
  or more. The next base may not start before the last breakout.
- **Held** is no close at or under the old top in the 20 sessions after. Until all 20 are in, the
  breakout is `open`, whatever it has done so far. A 5% rise is a fact of its own, not part of held.

Each breakout since 2018 is one answer, `breakout/<date>`; where the stock stands at its last stored
close is one more, `company`. Nothing is fetched: new prices come from "Pull the data", which needs
the Upstox sign-in, and this reads what is stored, signed in or not.

Three things differ from the studies, because the bars do. Upstox's are already adjusted for splits
and carry no traded value, so close times volume stands in for it. An opening jump that the studies
would have taken for a split or for a break (25% down, 60% up) starts a new series here, since these
bars should hold no unadjusted split. And the studies started a new series after any missed session;
a day bar does not say which days were sessions, so here it takes more than a week without one.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from statistics import median
from typing import Sequence

from tipcheckstore.save import Answer, Measure, RunSpec, save_run
from upstoxday.instruments import NIFTYBEES, company_instrument
from upstoxday.refresh import last_finished_session

from ..runner import ORIGIN, Context, Finished

CHECK_ID = "breakouts"
VERSION = "1.0.0"
SINCE = "2018-01-01"
SHORTEST, LONGEST = 15, 60
BAND, DRIFT = 0.12, 0.04
WATCH = 20
RISE = 0.05
VALUE_SESSIONS, VALUE_SEEN = 50, 30
MIN_VALUE = 1e8  # Rs 10 crore
WINDOWS = (5, 10, 21, 42, 63)
JUMP_DOWN, JUMP_UP = 0.75, 1.6
MAX_DAYS_APART = 7
"""NSE is never shut for a week, so bars further apart than this have a missed session between them."""

PARAMS = json.dumps(
    {
        "since": SINCE, "base_sessions": [SHORTEST, LONGEST], "band_pct": 100 * BAND,
        "drift_pct": 100 * DRIFT, "hold_sessions": WATCH, "rise_pct": 100 * RISE,
        "median_value_inr": MIN_VALUE, "value_sessions": [VALUE_SEEN, VALUE_SESSIONS],
        "windows": WINDOWS, "benchmark": "NIFTYBEES",
        "new_series_after": {"open_to_close": [JUMP_DOWN, JUMP_UP], "days_apart": MAX_DAYS_APART},
    },
    sort_keys=True,
    separators=(",", ":"),
)

DEPTH_WORDS = "Top to bottom, as a share of the bottom"
NOT_T17 = "the comparison with its sector is not part of this check"


@dataclass(frozen=True)
class Bar:
    day: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    value: float
    """Rupees traded that session; close times volume where the vendor gives none."""


@dataclass(frozen=True)
class Base:
    sessions: int
    top: float
    bottom: float

    @property
    def depth_pct(self) -> float:
        return 100 * (self.top - self.bottom) / self.bottom


@dataclass(frozen=True)
class Breakout:
    at: int  # the breakout session's place in its series
    base: Base


# --- the rule ---------------------------------------------------------------


def split_series(bars: Sequence[Bar]) -> list[list[Bar]]:
    """The bars in runs that one base may span: cut at a missed week and at a jump no split explains."""
    runs: list[list[Bar]] = []
    for bar in bars:
        if runs:
            last = runs[-1][-1]
            apart = (date.fromisoformat(bar.day) - date.fromisoformat(last.day)).days
            if apart <= MAX_DAYS_APART and JUMP_DOWN < bar.open / last.close < JUMP_UP:
                runs[-1].append(bar)
                continue
        runs.append([bar])
    return runs


def traded_value(bars: Sequence[Bar], t: int) -> float | None:
    """The median rupees traded a session over the 50 before `t`; None with fewer than 30 there."""
    before = bars[max(0, t - VALUE_SESSIONS):t]
    return median(b.value for b in before) if len(before) >= VALUE_SEEN else None


def find_base(bars: Sequence[Bar], t: int, floor: int) -> Base | None:
    """The longest base ending the session before `t` and starting no earlier than `floor`."""
    highs, lows = [], []
    top, bottom = float("-inf"), float("inf")
    for back in range(1, min(LONGEST, t - floor) + 1):
        bar = bars[t - back]
        top, bottom = max(top, bar.high), min(bottom, bar.low)
        if (top - bottom) / bottom > BAND:
            break  # a longer one is only deeper
        highs.append(top)
        lows.append(bottom)
    for sessions in range(len(highs), SHORTEST - 1, -1):
        if _drift([b.close for b in bars[t - sessions:t]]) <= DRIFT:
            return Base(sessions, highs[sessions - 1], lows[sessions - 1])
    return None


def _drift(closes: list[float]) -> float:
    """How far the closes' straight-line fit moves from first to last, as a share of their mean."""
    n = len(closes)
    mean, middle = sum(closes) / n, (n - 1) / 2
    slope = sum((i - middle) * (c - mean) for i, c in enumerate(closes)) / sum((i - middle) ** 2 for i in range(n))
    return abs(slope * (n - 1)) / mean


def find_breakouts(bars: Sequence[Bar]) -> list[Breakout]:
    """Every breakout in one unbroken series, oldest first."""
    found: list[Breakout] = []
    floor = 0
    for t in range(SHORTEST + 1, len(bars)):
        value = traded_value(bars, t)
        if value is None or value < MIN_VALUE:
            continue
        base = find_base(bars, t, floor)
        if base is not None and bars[t].close > base.top >= bars[t - 1].close:
            found.append(Breakout(t, base))
            floor = t
    return found


def fell_back(bars: Sequence[Bar], breakout: Breakout) -> int | None:
    """Sessions until the first close at or under the old top, within the 20 watched; None if none."""
    after = bars[breakout.at + 1:breakout.at + 1 + WATCH]
    return next((n for n, b in enumerate(after, 1) if b.close <= breakout.base.top), None)


# --- the answers ------------------------------------------------------------


def _base_measures(bars: Sequence[Bar], end: int, base: Base) -> list[Measure]:
    return [
        Measure("range_start", text=bars[end - base.sessions].day),
        Measure("range_end", text=bars[end - 1].day),
        Measure("range_sessions", base.sessions),
        Measure("range_top", base.top),
        Measure("range_bottom", base.bottom),
        Measure("depth", base.depth_pct),
    ]


def breakout_answer(company_id: int, bars: Sequence[Bar], breakout: Breakout, *, last_series: bool,
                    market: dict[str, float], inputs: list[tuple[str, int]]) -> Answer:
    """One breakout, with what came after it as far as the bars go."""
    t, base = breakout.at, breakout.base
    bar, after = bars[t], bars[t + 1:t + 1 + WATCH]
    back = fell_back(bars, breakout)
    complete = len(after) == WATCH

    def waiting(name: str, sessions: int) -> Measure:
        seen = len(bars) - 1 - t
        if last_series:
            return Measure(name, status="too_recent", reason=f"needs {sessions} sessions after it, and {seen} are in")
        return Measure(name, status="unavailable",
                       reason=f"the price series breaks {seen} sessions after it, and this needs {sessions}")

    def later(sessions: int) -> float:
        return 100 * (bars[t + sessions].close / bar.close - 1)

    volume = sum(b.volume for b in bars[max(0, t - 50):t]) / len(bars[max(0, t - 50):t])
    measures = _base_measures(bars, t, base) + [
        Measure("breakout_close", bar.close),
        Measure("volume_ratio_50d", bar.volume / volume) if volume
        else Measure("volume_ratio_50d", status="unavailable", reason="no volume in the 50 sessions before"),
        Measure("median_value_50d", traded_value(bars, t)),
        Measure("sessions_after", len(after)),
    ]
    if after:
        measures += [
            Measure("max_gain_20s", 100 * (max(b.high for b in after) / bar.close - 1)),
            Measure("max_drawdown_20s", 100 * (min(b.low for b in after) / bar.close - 1)),
        ]
    if back is not None:
        fail = bars[t + back]
        measures += [
            Measure("failed_back", text="yes"), Measure("fail_date", text=fail.day),
            Measure("fail_after", back), Measure("fail_vs_breakout", 100 * (fail.close / bar.close - 1)),
        ]
    else:
        measures.append(Measure("failed_back", text="no") if complete else waiting("failed_back", WATCH))
    rose = bool(after) and max(b.close for b in after) >= bar.close * (1 + RISE)
    measures.append(Measure("rise_confirmed_5pct", text="yes" if rose else "no") if rose or complete
                    else waiting("rise_confirmed_5pct", WATCH))
    measures.append(Measure("held_20", text="no" if back else "yes") if complete else waiting("held_20", WATCH))
    for name, sessions in (("gain_10s", 10), ("gain_20s", 20)):
        measures.append(Measure(name, later(sessions)) if t + sessions < len(bars) else waiting(name, sessions))
    for window in WINDOWS:
        name = f"from_breakout_{window}"
        if t + window >= len(bars):
            measures += [waiting(f"{name}_ret", window), waiting(f"{name}_x_nb", window)]
        else:
            measures.append(Measure(f"{name}_ret", later(window)))
            start, end = market.get(bar.day), market.get(bars[t + window].day)
            if start and end:
                measures.append(Measure(f"{name}_x_nb", later(window) - 100 * (end / start - 1)))
            else:
                why = ("the Nifty's prices (NIFTYBEES) have no bar on one of its two days" if market
                       else "no prices are held for the Nifty (NIFTYBEES)")
                measures.append(Measure(f"{name}_x_nb", status="unavailable" if market else "not_computed", reason=why))
        measures.append(Measure(f"{name}_x_sec", status="not_computed", reason=NOT_T17))
    code = ("held" if back is None else "not_held") if complete else ("open" if last_series else "series_ended")
    return Answer(company_id, CHECK_ID, f"breakout/{bar.day}", bar.day, code=code, measures=measures, inputs=inputs)


def state_answer(company_id: int, bars: Sequence[Bar], breakouts: Sequence[Breakout],
                 inputs: list[tuple[str, int]]) -> Answer:
    """Where the stock stands at its last stored close: `holding`, `fell_back`, `in_base` or `none`,
    or why that cannot be read. `bars` is the last unbroken series.

    A breakout is the state for the 20 sessions it is watched. One that fell back gives way to a new
    base as soon as there is one."""
    end = len(bars)

    def said(code: str | None, measures: Sequence[Measure] = (), status: str = "ok", reason: str | None = None) -> Answer:
        return Answer(company_id, CHECK_ID, "company", bars[-1].day, code=code, status=status, reason=reason,
                      measures=measures, inputs=inputs)

    latest = breakouts[-1] if breakouts else None
    watched = latest is not None and end - 1 - latest.at < WATCH
    back = fell_back(bars, latest) if latest and watched else None
    if latest and watched and back is None:
        return said("holding", _base_measures(bars, latest.at, latest.base))
    value = traded_value(bars, end)
    base = find_base(bars, end, latest.at if latest else 0) if value is not None and value >= MIN_VALUE else None
    if base is not None:
        return said("in_base", _base_measures(bars, end, base))
    if latest and watched:
        return said("fell_back", _base_measures(bars, latest.at, latest.base))
    if value is None:
        return said(None, status="before_price_history",
                    reason=f"only {end} sessions of unbroken prices are held, from {bars[0].day}, "
                           f"and the check needs {VALUE_SEEN}")
    if value < MIN_VALUE:
        return said(None, [Measure("median_value_50d", value)], "not_applicable",
                    f"it trades too thinly for this check: a median of Rs {value / 1e7:.1f} crore a session "
                    f"over the last {min(end, VALUE_SESSIONS)}, under the Rs 10 crore the studies asked for")
    return said("none")


# --- the store --------------------------------------------------------------


def current_series(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT series_id, fetched_at FROM price_series WHERE instrument_key = ? AND vendor = 'upstox'"
        " AND interval = 'day' AND adjustment = 'vendor_adjusted' AND superseded_by IS NULL"
        " ORDER BY series_id DESC LIMIT 1", (key,),
    ).fetchone()


def read_bars(conn: sqlite3.Connection, series_id: int, through: str) -> list[Bar]:
    """The series' bars up to the last finished session; a row with no price is no bar."""
    return [
        Bar(r["session_date"], r["open"], r["high"], r["low"], r["close"], r["volume"] or 0.0,
            r["close"] * (r["volume"] or 0.0))
        for r in conn.execute(
            "SELECT * FROM price_bar WHERE series_id = ? AND session_date <= ? AND open > 0 AND high > 0"
            " AND low > 0 AND close > 0 ORDER BY session_date", (series_id, through))
    ]


class Breakouts:
    check_id = CHECK_ID
    version = VERSION
    title = "Breakouts out of a base, and whether they held"
    card_order = 4
    params = PARAMS

    def run(self, ctx: Context) -> Finished:
        conn, started = ctx.conn, ctx.now()
        key = company_instrument(conn, ctx.company_id)
        series = current_series(conn, key) if key else None
        through = last_finished_session(ctx.clock()).isoformat()
        bars = read_bars(conn, series["series_id"], through) if series else []
        if not bars:
            if key is None:
                return Finished("cant_run", "The store has no current ISIN for this company, so it can hold no prices to read.",
                                "the store has no current ISIN for this company")
            return Finished(
                "cant_run",
                "No day prices are held for this company. Sign in to Upstox, pull its prices, and run this again.",
                "no day prices are held for this company",
            )
        split = self._split_since(ctx, series["fetched_at"], through)
        if split:
            return Finished(
                "cant_run",
                f"A {split['kind']} went ex on {split['ex_date']}, after these prices were pulled, so they are on "
                "the old share count. Pull the prices again, then run this.",
                f"a {split['kind']} went ex on {split['ex_date']}, after the last price pull",
            )

        ctx.say(f"Looking for bases and breakouts in {len(bars):,} sessions of stored prices")
        nifty = current_series(conn, NIFTYBEES)
        market = {b.day: b.close for b in read_bars(conn, nifty["series_id"], through)} if nifty else {}
        inputs = [("series", series["series_id"])]
        with_market = inputs + ([("series", nifty["series_id"])] if nifty else [])
        runs = split_series(bars)
        answers, last = [], []
        for run in runs:
            last = find_breakouts(run)
            answers += [
                breakout_answer(ctx.company_id, run, b, last_series=run is runs[-1], market=market, inputs=with_market)
                for b in last if run[b.at].day >= SINCE
            ]
        state = state_answer(ctx.company_id, runs[-1], last, inputs)
        gone = self._gone(ctx, {a.subject for a in answers}, inputs)

        self._correct_catalogue(conn)
        outcome = save_run(conn, RunSpec(
            company_id=ctx.company_id, check_id=CHECK_ID, version=VERSION, origin=ORIGIN, started_at=started,
            finished_at=ctx.now(), data_as_of=bars[-1].day, params=PARAMS,
        ), [*answers, state, *gone])

        codes = [a.code for a in answers]
        finished = codes.count("held") + codes.count("not_held")
        said = [f"{len(answers)} breakout{'' if len(answers) == 1 else 's'} since 2018 in the prices held to {bars[-1].day}; "
                f"{codes.count('held')} of the {finished} with 20 sessions behind them held."]
        if outcome.run_id is None:
            said.append("Nothing new since the last run.")
        if state.reason:
            said.append(f"Where it stands now is not read: {state.reason}.")
        return Finished("done", " ".join(said), None, outcome)

    @staticmethod
    def _split_since(ctx: Context, fetched_at: str, through: str) -> sqlite3.Row | None:
        """A split or bonus that went ex after the prices were pulled, its session now over."""
        pulled = last_finished_session(datetime.fromisoformat(fetched_at)).isoformat()
        return ctx.conn.execute(
            "SELECT kind, ex_date FROM corporate_action WHERE company_id = ? AND kind IN ('split', 'bonus')"
            " AND ex_date > ? AND ex_date <= ? ORDER BY ex_date DESC LIMIT 1", (ctx.company_id, pulled, through),
        ).fetchone()

    @staticmethod
    def _gone(ctx: Context, found: set[str], inputs: list[tuple[str, int]]) -> list[Answer]:
        """This check's own earlier breakouts that the prices, pulled again since, no longer show."""
        rows = ctx.conn.execute(
            "SELECT r.subject, r.subject_date FROM result r JOIN check_run c USING (run_id)"
            " WHERE r.company_id = ? AND r.check_id = ? AND r.subject LIKE 'breakout/%' AND c.origin = ?",
            (ctx.company_id, CHECK_ID, ORIGIN))
        return [
            Answer(ctx.company_id, CHECK_ID, r["subject"], r["subject_date"], status="not_applicable",
                   reason="no breakout on this day in the prices as they now stand", inputs=inputs)
            for r in rows if r["subject"] not in found
        ]

    @staticmethod
    def _correct_catalogue(conn: sqlite3.Connection) -> None:
        """A store seeded before the words were corrected says the depth is a share of the top."""
        with conn:
            conn.execute("UPDATE measure_def SET description = ? WHERE name = 'depth' AND description <> ?",
                         (DEPTH_WORDS, DEPTH_WORDS))


CHECK = Breakouts()
