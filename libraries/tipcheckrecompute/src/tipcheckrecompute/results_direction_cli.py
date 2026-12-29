"""`tipcheck-recompute-results-direction --db ... --financials ...`

Recomputes step 1 of design-report.md section 2.10 (results direction) over every row of a
`financials.csv`, and writes the answers through `tipcheckstore.save_run`."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

from tipcheckstore import connect

from .run import recompute_results_direction

IST = timezone(timedelta(hours=5, minutes=30))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tipcheck-recompute-results-direction",
        description="Recompute each release's results direction from financials.csv, no network.",
    )
    parser.add_argument("--db", required=True, type=Path, help="the store file to open")
    parser.add_argument("--financials", required=True, type=Path, help="financials.csv")
    parser.add_argument("--report", type=Path, help="write the unanswered-subjects diagnostics here, as JSON")
    args = parser.parse_args(argv)

    started_at = datetime.now(IST).isoformat(timespec="seconds")
    conn = connect(args.db)
    report = recompute_results_direction(conn, args.financials, started_at)

    print(f"companies seen        {report.companies_seen:>8,}")
    print(f"companies recomputed  {report.companies_recomputed:>8,}")
    print(f"companies unresolved  {len(report.companies_unresolved):>8,}")
    print(f"releases answered     {report.answered:>8,}")
    print(f"answers withdrawn     {report.withdrawn:>8,}")
    print(f"releases unanswered   {len(report.unanswered):>8,}")
    for status, count in sorted(report.status_counts.items()):
        print(f"  {status:<20} {count:>8,}")

    if args.report:
        args.report.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n")
        print(f"diagnostics written to {args.report}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
