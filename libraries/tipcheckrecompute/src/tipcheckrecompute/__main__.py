"""`tipcheck-recompute-pledges`: write the shareholding check's pledge measures (step 6, v5 method).

It reads only the store — the `filing` and `shareholding` tables a seed load or a filings pull
already put there — and makes no network call.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tipcheckstore import connect

from .pledges import recompute_all


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tipcheck-recompute-pledges",
        description="Recompute the shareholding check's pledge measures from the store (no network).",
    )
    parser.add_argument("--db", required=True, type=Path, help="the store file to open")
    args = parser.parse_args(argv)

    conn = connect(args.db)
    summary = recompute_all(conn)
    print(f"shareholding recomputed for {summary.companies_run:,} companies")
    print(f"  added        {summary.added:>8,}")
    print(f"  overwritten  {summary.overwritten:>8,}")
    print(f"  kept         {summary.kept:>8,}")
    print(f"  skipped      {summary.skipped:>8,}  (same inputs, same version)")
    for category, n in sorted(summary.left_out.items()):
        print(f"  not written  {n:>8,}  ({category})")
    if summary.companies_with_no_quarter_end_filing:
        print(
            f"  {len(summary.companies_with_no_quarter_end_filing):,} companies have no quarter-end "
            "shareholding filing in the store and were not run; see company_id below"
        )
        print(f"    {summary.companies_with_no_quarter_end_filing}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
