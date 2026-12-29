"""`tipcheck-bhavcopy`: fetch NSE's daily files for a span of dates into the data folder and store."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from tipcheckstore import connect

from .fetch import Client
from .load import load_range


def main(argv: list[str] | None = None, client: Client | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tipcheck-bhavcopy",
        description="Fetch NSE's daily bhavcopy, one file per session, keep it raw and load its "
        "bars. Exits 0 when every date was loaded, held or absent, 1 when one failed or NSE "
        "refused, 2 when the dates asked for cannot be served.",
    )
    parser.add_argument("--data", required=True, type=Path, help="the data folder (holds raw/)")
    parser.add_argument("--db", required=True, type=Path, help="the store file")
    parser.add_argument("--from", required=True, type=date.fromisoformat, dest="first",
                        metavar="YYYY-MM-DD", help="the first date")  # fmt: skip
    parser.add_argument("--to", required=True, type=date.fromisoformat, dest="last",
                        metavar="YYYY-MM-DD", help="the last date, included")  # fmt: skip
    parser.add_argument("--refetch", action="store_true",
                        help="ask again for dates already held, to pick up a corrected file")  # fmt: skip
    args = parser.parse_args(argv)

    if not args.db.exists():
        # The app builds its store from the seed only when there is no file, so an unseeded one
        # made here would leave it with no companies.
        print(f"tipcheck-bhavcopy: no store at {args.db}; make it with tipcheck-load-seed first",
              file=sys.stderr)  # fmt: skip
        return 2
    conn = connect(args.db)
    try:
        days = load_range(
            conn, args.data, args.first, args.last, client or Client(), refetch=args.refetch
        )
    except ValueError as error:
        print(f"tipcheck-bhavcopy: {error}", file=sys.stderr)
        return 2
    counts: Counter[str] = Counter()
    for day in days:
        counts[day.outcome] += 1
        bad = day.outcome in ("failed", "refused")
        print(f"{day.day}  {day.outcome:<9}  {day.detail}", file=sys.stderr if bad else sys.stdout,
              flush=True)  # fmt: skip
        if day.stops_run:
            print(f"stopped at {day.day}: later dates were not asked for", file=sys.stderr)
    print(", ".join(f"{n} {outcome}" for outcome, n in sorted(counts.items())))
    return 1 if counts["failed"] or counts["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
