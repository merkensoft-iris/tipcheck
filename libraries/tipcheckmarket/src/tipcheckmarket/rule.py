"""The average and the median stock bought at a day's close and held for some sessions.

The rule:

1. Ordinary shares only, equal weight, one price per share and day.
2. A split, bonus or consolidation is undone with NSE's listed ratio. A ratio that would leave a move
   of -30% or lower, or +43% or higher, did not happen that day and is not used.
3. Such a move that is left after that is unexplained. The share is left out of every window that
   spans it, and counted. No ratio is ever worked out from the price.
4. A share under 1 rupee on the buying day is left out: one 5-paise tick is 5% or more there.
5. A share with no price on the last day (suspended, delisted) keeps its last one.
6. A share is followed across a change of ISIN by the list of changes, never by a similar name.

Dividends are not added, as they are not in the Nifty 50 price index.
"""

from __future__ import annotations

import math
from array import array
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from itertools import compress
from operator import eq, itemgetter, truediv
from typing import Callable, Iterable, Iterator, Sequence

from .actions import Action, IsinChange, ratio

WINDOWS = (1, 5, 10, 21, 42, 63)
"""In sessions. 1 is the day after the buying day, 5 a week, 21 about a month, 63 about a quarter."""

FALL, RISE = 0.7, 1 / 0.7
"""A move to `FALL` of the price or under, or to `RISE` or over, is too big to be one day's trading."""

LOWEST_PRICE = 1.0

# A listed symbol is looked for on the ex-date's session, the 5 after it and then the 7 before it:
# a share need not trade on the very day, and can be renamed about then.
LOOK_AFTER, LOOK_BEFORE = 5, 7

ORDINARY_SHARE = "01"
"""The two digits of an Indian ISIN that say what kind of security it is."""


def is_ordinary_share(isin: str) -> bool:
    return isin.startswith("INE") and isin[7:9] == ORDINARY_SHARE


@dataclass(frozen=True)
class Session:
    """One day's closes: the same place in the two lists is one share."""

    day: str
    shares: Sequence[tuple[str, str]]  # (ISIN, symbol)
    closes: Sequence[float]


@dataclass(frozen=True)
class Average:
    """What the market's shares did from the close of `bought` to the close of `sold`, in percent."""

    bought: str
    window: int
    sold: str
    average: float
    median: float
    stocks: int  # averaged
    unexplained: int  # left out by 3
    under_one_rupee: int  # left out by 4
    on_last_price: int  # of `stocks`, those with no price on `sold`


@dataclass
class Report:
    """What the ratios did, for the command to say."""

    shares: int = 0
    prices: int = 0
    ratios_read: int = 0
    unreadable: list[Action] | None = None
    not_traded: int = 0  # listed, but the symbol has no price near the ex-date
    used: int = 0
    not_used: list[tuple[str, str, float]] | None = None  # (symbol, day, factor)
    unexplained: int = 0


def averages(
    sessions: Sequence[Session],
    actions: Iterable[Action],
    changes: Iterable[IsinChange],
    windows: Sequence[int] = WINDOWS,
    report: Report | None = None,
) -> Iterator[Average]:
    """Every buying day's average for each window that has finished, oldest day first.

    `sessions` are every session in order; a missing one would make each window over it a day long.
    """
    report = report if report is not None else Report()
    days = [session.day for session in sessions]
    number = _shares(sessions, changes)
    ratios = _ratios_by_share(sessions, days, actions, number, report)
    report.shares = len(set(number.values()))
    report.prices = sum(len(session.closes) for session in sessions)

    # By session and share: the last price adjusted for the ratios so far, and how many unexplained
    # moves there have been. Two shares' levels do not compare, but one share's two days do.
    levels, moves = _levels(sessions, days, number, ratios, report)

    traded = [frozenset(number[isin] for isin, _ in session.shares) for session in sessions]
    for at, session in enumerate(sessions):
        ends = [w for w in windows if at + w < len(sessions)]
        if not ends:
            return
        bought = sorted({
            number[isin]
            for (isin, _), close in zip(session.shares, session.closes)
            if close >= LOWEST_PRICE
        })  # fmt: skip
        if not bought:
            continue
        # Twenty million returns: picked and divided a list at a time, which is several times faster.
        pick = _picker(bought)
        cost, moved = pick(levels[at]), pick(moves[at])
        for window in ends:
            then, moved_then = pick(levels[at + window]), pick(moves[at + window])
            returns = map(truediv, then, cost)
            if moved_then != moved:
                returns = compress(returns, map(eq, moved_then, moved))
            returns = sorted(returns)
            if not returns:
                continue
            gone = set(bought) - traded[at + window]
            yield Average(
                bought=session.day,
                window=window,
                sold=sessions[at + window].day,
                average=100 * (math.fsum(returns) / len(returns) - 1),
                median=100 * (_middle(returns) - 1),
                stocks=len(returns),
                unexplained=len(bought) - len(returns),
                under_one_rupee=len(traded[at]) - len(bought),
                on_last_price=sum(moves[at + window][share] == moves[at][share] for share in gone),
            )


def _picker(places: list[int]) -> Callable[[Sequence], tuple]:
    """Takes those places out of a list, as a tuple however few there are."""
    if len(places) == 1:
        return lambda values: (values[places[0]],)
    return itemgetter(*places)


def _middle(ordered: list[float]) -> float:
    half = len(ordered) // 2
    return ordered[half] if len(ordered) % 2 else (ordered[half - 1] + ordered[half]) / 2


def _shares(sessions: Sequence[Session], changes: Iterable[IsinChange]) -> dict[str, int]:
    """Each ISIN's share: every ISIN a share has had is one number."""
    last_day = sessions[-1].day if sessions else ""
    next_isin = {c.old: c.new for c in changes if c.first_date <= last_day}

    def latest(isin: str) -> str:
        seen = set()
        while isin in next_isin and isin not in seen:
            seen.add(isin)
            isin = next_isin[isin]
        return isin

    numbers: dict[str, int] = {}
    isins = dict.fromkeys(isin for session in sessions for isin, _ in session.shares)
    return {isin: numbers.setdefault(latest(isin), len(numbers)) for isin in isins}


def _ratios_by_share(sessions, days, actions, number, report) -> dict[int, list[tuple[int, float]]]:
    """Each share's listed ratios, as (session they took effect on, factor)."""
    symbols: dict[int, dict[str, int]] = {}  # built only for the sessions near an action

    def share_of(symbol: str, at: int) -> int | None:
        after = range(at, min(at + LOOK_AFTER + 1, len(days)))
        before = range(at - 1, max(at - LOOK_BEFORE - 1, -1), -1)
        for near in (*after, *before):
            if near not in symbols:
                symbols[near] = {name: number[isin] for isin, name in sessions[near].shares}
            if symbol in symbols[near]:
                return symbols[near][symbol]
        return None

    report.unreadable = []
    found: dict[int, list[tuple[int, float]]] = defaultdict(list)
    seen = set()
    for action in actions:
        at = bisect_left(days, action.ex_date)
        if at == len(days):
            continue  # after the last session held
        share = share_of(action.symbol, at)
        if share is None:
            report.not_traded += 1
            continue
        listed = ratio(action.purpose)
        if listed is None:
            report.unreadable.append(action)
            continue
        # NSE can list one event twice in different words; a split and a bonus are two.
        event = (share, at, listed.kind, round(listed.factor, 6))
        if event not in seen:
            seen.add(event)
            found[share].append((at, listed.factor))
            report.ratios_read += 1
    return found


def _levels(sessions, days, number, ratios, report) -> tuple[list[array], list[array]]:
    shares = len(set(number.values()))
    level, moved = array("d", [math.nan]) * shares, array("H", [0]) * shares
    last: list[tuple[int, float] | None] = [None] * shares  # the session and close it last traded at
    undone = [1.0] * shares
    levels, moves = [], []
    report.not_used = []
    for at, session in enumerate(sessions):
        for (isin, symbol), close in zip(session.shares, session.closes):
            share = number[isin]
            if (before := last[share]) is not None:
                since, old = before
                move = close / old
                factor = math.prod(f for on, f in ratios.get(share, ()) if since < on <= at)
                if factor != 1.0:
                    if FALL < move * factor < RISE:
                        undone[share] *= factor
                        move *= factor
                        report.used += 1
                    else:
                        report.not_used.append((symbol, days[at], factor))
                if not FALL < move < RISE:
                    moved[share] += 1
                    report.unexplained += 1
            last[share] = (at, close)
            level[share] = close * undone[share]
        levels.append(level[:])
        moves.append(moved[:])
    return levels, moves
