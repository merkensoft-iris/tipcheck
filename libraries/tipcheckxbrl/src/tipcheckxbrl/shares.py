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
"""

from __future__ import annotations

import sqlite3

from .method import ShareCount

RULE = "share_count_from_shp/1"


def share_count(conn: sqlite3.Connection, company_id: int, on_date: str) -> ShareCount | None:
    """The count knowable on `on_date`, or None when no shareholding filing reports one by then."""
    row = conn.execute(
        "SELECT f.filing_id, sh.as_of, sh.total_shares"
        "  FROM filing f JOIN shareholding sh USING (filing_id)"
        " WHERE f.company_id = ? AND f.kind = 'shareholding'"
        "   AND sh.as_of IS NOT NULL AND sh.as_of <= ? AND sh.total_shares > 0"
        " ORDER BY sh.as_of DESC, ifnull(f.broadcast_at, '') DESC, f.filing_id DESC LIMIT 1",
        (company_id, on_date),
    ).fetchone()
    if row is None:
        return None
    factor, applied = 1.0, []
    for action in conn.execute(
        "SELECT ex_date, kind, ratio_num, ratio_den FROM corporate_action"
        " WHERE company_id = ? AND kind IN ('split', 'bonus') AND ex_date > ? AND ex_date <= ?"
        "   AND ratio_num > 0 AND ratio_den > 0 ORDER BY ex_date",
        (company_id, row["as_of"], on_date),
    ):
        step = action["ratio_num"] / action["ratio_den"]
        factor *= step
        applied.append(f"x{step:g} {action['kind']} {action['ex_date']}")
    words = f"shareholding filing as of {row['as_of']}: {row['total_shares']:,.0f} shares"
    if applied:
        words += ", carried by " + ", ".join(applied)
    return ShareCount(shares=row["total_shares"] * factor, source=words, filing_id=row["filing_id"])
