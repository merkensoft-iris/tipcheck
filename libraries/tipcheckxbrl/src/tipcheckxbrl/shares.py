"""The share count a valuation is struck on: the company's own shareholding filing (call 6).

`share_count_from_shp/1`, the rule the seed corrected the study's imports with
(`libraries/tipcheckseed/src/tipcheckseed/correct.py`), applied here to every release rather than
only to the ones the study priced on a share count implied from profit over EPS:

1. take the total shares of the latest shareholding filing whose `as_of` is on or before the
   price date (a tie on `as_of` goes to the later broadcast);
2. multiply it by every split or bonus in the store's `corporate_action` table with an ex-date
   after that `as_of` and up to the price date.

v4 took its count from the results filing (paid-up capital over face value) and, where that was
not tagged, from profit over EPS — 292 of the 550's releases. The second is wrong whenever the EPS
is on a different share base, as NAZARA's July-September 2025 release shows (79.9M shares implied,
370.5M filed after its 4:1 bonus-and-split). The shareholding filing has no such failure.

**An adjusted close needs a carried count.** Upstox adjusts its whole price history for every split
and bonus up to the pull, so its close for 13 Feb 2025 is NAZARA's traded close divided by 4. The
market value is the traded close times the count then, which is the adjusted close times the count
carried across the same actions — step 2 again, from the price date up to the date the prices are
adjusted to. Carrying it needs every split and bonus in that span to be in `corporate_action`, so
the count is checked against the shareholding filing as of that later date: when the two differ by
more than share issuance explains (`UNRECORDED_ACTION`), an action is missing from the store and no
count is given, rather than a market value that is off by the split.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .method import ShareCount

RULE = "share_count_from_shp/1"
UNRECORDED_ACTION = 1.5
"""A count carried to a later date and that date's own filing more than this ratio apart: a split
or bonus is missing from `corporate_action` (issuance alone moves a count by a few percent)."""


@dataclass(frozen=True)
class NoCount:
    """Why there is no share count for the date."""

    reason: str


def _filed(conn: sqlite3.Connection, company_id: int, on_date: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT f.filing_id, sh.as_of, sh.total_shares"
        "  FROM filing f JOIN shareholding sh USING (filing_id)"
        " WHERE f.company_id = ? AND f.kind = 'shareholding'"
        "   AND sh.as_of IS NOT NULL AND sh.as_of <= ? AND sh.total_shares > 0"
        " ORDER BY sh.as_of DESC, ifnull(f.broadcast_at, '') DESC, f.filing_id DESC LIMIT 1",
        (company_id, on_date),
    ).fetchone()


def _actions(conn: sqlite3.Connection, company_id: int, after: str, upto: str) -> tuple[float, list[str]]:
    """The factor of the splits and bonuses with an ex-date in (after, upto], and what they were."""
    factor, applied = 1.0, []
    for action in conn.execute(
        "SELECT ex_date, kind, ratio_num, ratio_den FROM corporate_action"
        " WHERE company_id = ? AND kind IN ('split', 'bonus') AND ex_date > ? AND ex_date <= ?"
        "   AND ratio_num > 0 AND ratio_den > 0 ORDER BY ex_date",
        (company_id, after, upto),
    ):
        step = action["ratio_num"] / action["ratio_den"]
        factor *= step
        applied.append(f"x{step:g} {action['kind']} {action['ex_date']}")
    return factor, applied


def share_count(
    conn: sqlite3.Connection, company_id: int, on_date: str, carry_to: str | None = None
) -> ShareCount | NoCount:
    """The count on `on_date` — carried to `carry_to` when the close is adjusted to that date."""
    row = _filed(conn, company_id, on_date)
    if row is None:
        return NoCount(f"no shareholding filing as of {on_date} reports a share count")
    factor, applied = _actions(conn, company_id, row["as_of"], on_date)
    words = f"shareholding filing as of {row['as_of']}: {row['total_shares']:,.0f} shares"
    if carry_to is not None and carry_to > on_date:
        later_factor, later = _actions(conn, company_id, on_date, carry_to)
        factor *= later_factor
        applied += [f"{a} (the close is adjusted to {carry_to})" for a in later]
        # The latest filing by `carry_to` must agree with this one carried to its own date.
        check = _filed(conn, company_id, carry_to)
        if check is not None and check["filing_id"] != row["filing_id"]:
            expected = row["total_shares"] * _actions(conn, company_id, row["as_of"], check["as_of"])[0]
            if not 1 / UNRECORDED_ACTION <= check["total_shares"] / expected <= UNRECORDED_ACTION:
                return NoCount(
                    f"the shareholding filings move from {row['total_shares']:,.0f} shares (as of "
                    f"{row['as_of']}) to {check['total_shares']:,.0f} (as of {check['as_of']}) with no split "
                    f"or bonus on record to explain it, so a close adjusted to {carry_to} cannot be paired "
                    f"with a count"
                )
    if applied:
        words += ", carried by " + ", ".join(applied)
    return ShareCount(shares=row["total_shares"] * factor, source=words, filing_id=row["filing_id"])
