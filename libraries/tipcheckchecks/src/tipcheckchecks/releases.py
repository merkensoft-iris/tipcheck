"""What the checks that follow the price after each results release share: which releases, what stops
such a check, which answers of the studies it must not write over with a gap, and a number less what
it is read against. Not a check, and nothing here computes an answer."""

from __future__ import annotations

import sqlite3
from typing import Callable, Sequence

from tipcheckstore.save import Answer, Measure
from upstoxday import NIFTYBEES_NAME, company_instrument

from .benchmarks import Benchmarks, Gap, split_since
from .runner import Context, Finished

SINCE = "2018-01-01"


def measure(name: str, value: float | str | Gap) -> Measure:
    if isinstance(value, Gap):
        return Measure(name, status=value.status, reason=value.reason)
    return Measure(name, text=value) if isinstance(value, str) else Measure(name, value)


def less(stock: float | Gap, other: float | Gap) -> float | Gap:
    """The stock less what it is read against, in points; either one's gap is the difference's."""
    return stock if isinstance(stock, Gap) else other if isinstance(other, Gap) else stock - other


def releases_since_2018(ctx: Context) -> list[sqlite3.Row] | Finished:
    """The company's releases since 2018, oldest first, or why there is none to follow. Where a revision
    was filed later, the first filing is the release: the price answered that one."""
    if company_instrument(ctx.conn, ctx.company_id) is None:
        return Finished("cant_run", "The store has no current ISIN for this company, so it can hold no prices to read.",
                        "the store has no current ISIN for this company")
    rows = ctx.conn.execute(
        "SELECT filing_id, period_end, basis, broadcast_at FROM filing WHERE company_id = ? AND kind = 'results'"
        " AND basis IS NOT NULL AND period_end >= ?"
        " ORDER BY period_end, basis, broadcast_at IS NULL, broadcast_at, filing_id", (ctx.company_id, SINCE)).fetchall()
    first: dict[tuple[str, str], sqlite3.Row] = {}
    for row in rows:
        first.setdefault((row["period_end"], row["basis"]), row)
    return list(first.values()) or Finished(
        "cant_run", "No results filing since 2018 is listed for this company in this store, so there is no release to follow.",
        "no results filing since 2018 is listed for this company")


def prices_missing(ctx: Context, marks: Benchmarks, through: str) -> Finished | None:
    """What stops the check before it reads a release: no prices, or prices on an old share count."""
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


def no_answer(answer: Answer, studied: sqlite3.Row) -> bool:
    return answer.status != "ok"


def without_gaps_over_studies(
    ctx: Context, check_id: str, answers: Sequence[Answer], is_gap: Callable[[Answer, sqlite3.Row], bool] = no_answer,
) -> tuple[list[Answer], str | None]:
    """The answers to save, and how many releases keep a study's answer: one a study answered and this run
    cannot (`is_gap`) is left out, so that an answer is never written over with a gap."""
    studied = {row["subject"]: row for row in ctx.conn.execute(
        "SELECT r.subject, r.code FROM result r JOIN check_run c USING (run_id)"
        " WHERE r.company_id = ? AND r.check_id = ? AND r.status = 'ok' AND c.origin = 'study_import'",
        (ctx.company_id, check_id))}
    left = [a for a in answers if a.subject in studied and is_gap(a, studied[a.subject])]
    if not left:
        return list(answers), None
    kept = f"{len(left)} release{'' if len(left) == 1 else 's'} keep{'s' if len(left) == 1 else ''} the studies' answer"
    return [a for a in answers if a not in left], f"{kept}, because {left[0].reason}"


def parts_missing(marks: Benchmarks, windows: Sequence[int]) -> list[str]:
    """What the whole run is without: the average and the median stock, or the sector index's prices."""
    missing = []
    gap = marks.market_gap(windows)
    if gap is not None:
        missing.append(f"the average and the median stock are not available: {gap.reason}")
    if isinstance(marks.sector, Gap) and marks.sector_name:
        missing.append(marks.sector.reason)
    return missing


def define(conn: sqlite3.Connection, check_id: str, measures: Sequence[tuple[str, str, str, str | None]]) -> None:
    """The measures a check adds to the studies' (names, not answers)."""
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO measure_def (name, label, unit, check_id, description) VALUES (?,?,?,?,?)",
            [(name, label, unit, check_id, words) for name, label, unit, words in measures])
