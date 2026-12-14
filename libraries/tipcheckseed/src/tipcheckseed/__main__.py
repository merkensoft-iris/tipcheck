"""`tipcheck-seed`: build the committed seed pack from the studies' own files.

It reads; it never fetches. Both input trees are given on the command line, because they live
wherever the fleet keeps them and nothing in TipCheck should assume a path on someone's host.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tipcheckstore.pack import write_pack

from .build import SEED_VERSION, Builder
from .inputs import Inputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tipcheck-seed",
        description="Build the TipCheck seed pack from the studies' own output files.",
    )
    parser.add_argument("--staged", required=True, type=Path,
                        help="the tree holding the study folders (rows4_15.json, cases.json, shp/)")
    parser.add_argument("--recovered", required=True, type=Path,
                        help="the tree holding the recovered batch files, host paths preserved")
    parser.add_argument("--out", required=True, type=Path, help="where to write seed/<version>/")
    parser.add_argument("--version", default=SEED_VERSION, help="the seed version to stamp")
    args = parser.parse_args(argv)

    builder = Builder(Inputs(args.staged, args.recovered), version=args.version)
    pack = builder.run()
    write_pack(pack, args.out)
    counts = pack.counts()
    width = max(len(name) for name in counts)
    print(f"seed {pack.version} written to {args.out}")
    for name, count in counts.items():
        print(f"  {name:<{width}}  {count:>8,}")
    for note, value in pack.manifest["notes"].items():
        if isinstance(value, (int, float)):
            print(f"  note: {note} = {value}")
        elif isinstance(value, list):
            print(f"  note: {note} = {len(value)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
