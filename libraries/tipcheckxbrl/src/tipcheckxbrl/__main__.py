"""`tipcheck-xbrl fetch`, `run` and `compare`: step 5 of the recompute, from the command line."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from tipcheckstore import connect

from . import compare as comparing
from . import fetch as fetching
from .prices import NoPrices, StorePrices
from .run import IST, StoredStep1, in_quiet_hours, recompute_company


def _companies(conn, symbols: list[str] | None) -> list[tuple[int, str]]:
    if symbols is None:
        rows = conn.execute(
            "SELECT DISTINCT f.company_id, c.display_name FROM filing f JOIN company c USING (company_id)"
            " WHERE f.kind = 'results' ORDER BY c.display_name"
        ).fetchall()
        return [(r["company_id"], r["display_name"]) for r in rows]
    out = []
    for symbol in symbols:
        row = conn.execute(
            "SELECT a.company_id, c.display_name FROM company_alias a JOIN company c USING (company_id)"
            " WHERE a.kind = 'nse_symbol' AND upper(a.value) = upper(?) LIMIT 1",
            (symbol,),
        ).fetchone()
        if row is None:
            raise SystemExit(f"no company in the store has the NSE symbol {symbol!r}")
        out.append((row["company_id"], row["display_name"]))
    return out


def _selection(p: argparse.ArgumentParser) -> None:
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--symbol", action="append", metavar="SYMBOL", help="a company, by NSE symbol (repeatable)")
    who.add_argument("--all", action="store_true", help="every company with results filings in the store")


def main(argv: list[str] | None = None, *, clock=lambda: datetime.now(IST)) -> int:
    parser = argparse.ArgumentParser(prog="tipcheck-xbrl", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    f = sub.add_parser("fetch", help="fetch the listed XBRL files not yet in the data folder, via nsefilings")
    f.add_argument("--db", required=True, type=Path, help="the store, e.g. data/tipcheck.sqlite")
    f.add_argument("--data-dir", required=True, type=Path, help="the TipCheck data folder, e.g. data")
    f.add_argument("--nsefilings", required=True, type=Path,
                   help="trader-essence's libraries/nsefilings/src: the one tool allowed to ask NSE")
    _selection(f)
    f.add_argument("--since", help="only periods ending on or after this ISO date")
    f.add_argument("--until", help="only periods ending on or before this ISO date")
    f.add_argument("--limit", type=int, help="ask for at most this many files")
    f.add_argument("--dry-run", action="store_true", help="list what would be asked for, and ask nothing")

    r = sub.add_parser("run", help="recompute step 5 for companies, from the files in the data folder")
    r.add_argument("--db", required=True, type=Path)
    r.add_argument("--data-dir", required=True, type=Path)
    _selection(r)
    r.add_argument("--verbose", action="store_true", help="list every release not answered, not just the counts")
    r.add_argument("--step1", choices=("stored", "none"), default="none",
                   help="results_quality: merge the signs into step 1's answer already saved in the store "
                        "(run step 1 first), or write no results_quality (default)")
    r.add_argument("--prices", choices=("store", "none"), default="store",
                   help="closes from the store's day bars (default; none there yet prices nothing), or none at all")

    c = sub.add_parser("compare", help="count where the recomputed answers agree with the study's events.csv")
    c.add_argument("--db", required=True, type=Path)
    c.add_argument("--events", required=True, type=Path, help="the 550's events.csv, one row per release")
    c.add_argument("--differences", type=Path, help="write every difference to this CSV")

    args = parser.parse_args(argv)
    if args.command == "compare":
        result = comparing.compare(connect(args.db, read_only=True), args.events)
        for check, n in sorted(result.not_recomputed.items()):
            print(f"{check}\t{n} releases not recomputed")
        for (check, name), counts in sorted(result.counts.items()):
            print(f"{check}\t{name}\t" + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        if args.differences:
            comparing.write_differences(result, args.differences)
        return 0
    conn = connect(args.db)
    symbols = None if args.all else args.symbol

    if args.command == "fetch":
        files = fetching.wanted(conn, args.data_dir, symbols, limit=args.limit, since=args.since,
                                until=args.until)
        if args.dry_run:
            for want in files:
                print(f"{want.symbol}\t{want.locator}\t{want.url}")
            print(f"{len(files)} files would be asked for", file=sys.stderr)
            return 0
        nse = fetching.load_nsefilings(args.nsefilings)
        report = fetching.fetch(conn, args.data_dir, files, nse, clock=clock, log=lambda m: print(m, flush=True))
        print(f"asked {report.asked}: fetched {len(report.fetched)}, 404 {len(report.absent)}, "
              f"failed {len(report.failed)}" + (f"; STOPPED, NSE refused: {report.refused}" if report.refused else "")
              + (f"; stopped: {report.stopped}" if report.stopped else ""))
        return report.exit_code

    for company_id, name in _companies(conn, symbols):
        if args.all and in_quiet_hours(clock()):
            print("stopped: run --all is a heavy job, and 08:00-16:30 IST on a weekday is not its time",
                  file=sys.stderr)
            return fetching.EXIT_MARKET_HOURS
        prices = StorePrices(conn) if args.prices == "store" else NoPrices()
        report = recompute_company(conn, company_id, args.data_dir, prices=prices,
                                   step1=StoredStep1() if args.step1 == "stored" else None)
        for check, outcome in report.outcomes.items():
            wrote = "wrote nothing" if outcome is None or outcome.run_id is None else (
                f"run {outcome.run_id}: {outcome.added} added, {outcome.overwritten} overwritten, "
                f"{outcome.kept} kept")
            print(f"{name}\t{check}\t{report.answered[check]} answered\t{wrote}")
            if args.verbose:
                for subject, why in report.not_answered[check]:
                    print(f"{name}\t{check}\tnot answered\t{subject}\t{why}")
            else:
                for why, n in Counter(why for _, why in report.not_answered[check]).most_common():
                    print(f"{name}\t{check}\t{n} not answered\t{why}")
        for check, why in report.waiting.items():
            print(f"{name}\t{check}\twaiting\t{why}")
        for locator in report.held_back_at_import:
            print(f"{name}\theld back at import\t{locator}")
        for subject, why in report.disagreements:
            print(f"{name}\tfile and store disagree\t{subject}\t{why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
