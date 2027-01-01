"""`tipcheck-market`: load a folder of NSE's daily files, and work out the average and median stock."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .load import Loaded, LoadFailed, load_folder
from .marketfile import FILE_NAME, NotAMarketFile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tipcheck-market",
        description="Load a folder of NSE's whole-market daily files that is already on this computer "
        f"into {FILE_NAME} in the data folder, and work out the average and the median stock for every "
        "buying day. NSE is not asked and the folder is only read. Exits 0 when the load is whole, 1 "
        "when nothing was written.",
    )
    parser.add_argument("folder", type=Path, help="the folder; files are found anywhere inside it")
    parser.add_argument("--data", required=True, type=Path, help="the data folder")
    parser.add_argument("--to", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="read no daily file after this date")  # fmt: skip
    args = parser.parse_args(argv)
    try:
        done = load_folder(args.folder, args.data, to=args.to, say=lambda words: print(words, flush=True))
    except (LoadFailed, NotAMarketFile) as error:
        print(f"tipcheck-market: nothing was written: {error}", file=sys.stderr)
        return 1
    for line in words(done):
        print(line)
    return 0


def words(done: Loaded) -> list[str]:
    said = [f"{done.sessions} sessions loaded; {done.held} held, {done.first} to {done.last}"]
    if (report := done.report) is not None:
        not_used = ", ".join(f"{symbol} {day}" for symbol, day, _ in report.not_used or ())
        said += [
            f"{report.shares} companies, {report.prices} prices, {done.averages} averages",
            f"{report.ratios_read} listed splits and bonuses read, {report.used} used; "
            f"{len(report.not_used or ())} did not fit the price"
            + (f" ({not_used})" if not_used else "")
            + f"; {len(report.unreadable or ())} give no ratio of shares; "
            f"{report.not_traded} for shares with no price near the day",
            f"{report.unexplained} moves of -30% or +43% are left unexplained",
        ]
    else:
        said.append("nothing had changed, so the averages stand")
    if done.actions_through and done.actions_through < done.last:
        said.append(f"NSE's list of splits and bonuses ends on {done.actions_through}: one after that is "
                    "left out as unexplained, or not seen if it is small")  # fmt: skip
    return said


if __name__ == "__main__":
    sys.exit(main())
