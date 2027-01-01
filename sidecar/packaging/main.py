"""The sidecar's entry in a packaged app: the embedded interpreter runs this file, and PyInstaller
freezes it. `scripts/build-sidecar.sh` copies `tipchecksidecar/`, `tipcheckstore/`, `upstoxday/`,
`tipcheckrecompute/`, `tipcheckxbrl/`, `nsebhavcopy/`, `tipcheckmarket/` and `tipcheckchecks/` beside
it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tipchecksidecar.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
