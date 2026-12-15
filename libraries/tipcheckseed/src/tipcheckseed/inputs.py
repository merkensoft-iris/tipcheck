"""Where the studies' own files are, and how to read each one.

Two tiers, both given on the command line and never fetched:

* **staged** — the study folders as the fleet keeps them: `rows4_15.json` (the 15 companies'
  releases), `cases.json` (their forward windows), the 515 per-company shareholding files, and
  `b907_shp.json` (the 907 breakouts' outcomes).
* **recovered** — the batch files copied back off the research hosts, with their host paths kept:
  `financials.csv` and `manifest.csv` (every results filing of the 550), `shareholding.csv`,
  `breakouts.csv` (the 907 scan), `breakouts_long.csv` (2014-2025), `summary.csv` (the 125
  investigated breakouts) and `events.csv` (every priced release of the 550).

Four copies of `events.csv` survive. One is read; the other three are hashed, compared column by
column and recorded in the manifest as verified duplicates, which is why they are listed here.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator


@dataclass(frozen=True)
class Input:
    """One file the seed reads: where it is, which study produced it, and what it holds."""

    name: str
    tier: str  # staged | recovered
    path: str
    study_id: str
    what: str
    optional: bool = False


INPUTS: tuple[Input, ...] = (
    Input(
        "rows4_15", "staged",
        "results-reaction-18-v4-forward/inputs/rows4_15.json",
        "results-reaction-18-v4-forward",
        "387 releases of 15 companies, with the reaction, quality, balance-sheet and valuation work",
    ),
    Input(
        "cases", "staged",
        "results-reaction-18-v4-forward/data/cases.json",
        "results-reaction-18-v4-forward",
        "forward windows: 75 releases of the 15, and 18 results-led breakouts",
    ),
    Input(
        "b907_shp", "staged",
        "results-reaction-18-v5/data/b907_shp.json",
        "breakout-scan",
        "the 907 breakouts' outcome groups and the shareholding state at each",
    ),
    Input(
        "shp_dir", "staged",
        "results-reaction-18-v5/data/shp",
        "results-reaction-18-v5",
        "515 companies' shareholding filings, 15,318 in all",
    ),
    Input(
        "financials", "recovered",
        "mnt/ubtwo-data/research-shared/nse-filings/breakout-550/financials.csv",
        "breakout-550-harvest",
        "every results filing of 514 companies, 2018-2026, with EPS, revenue and profit",
    ),
    Input(
        "manifest", "recovered",
        "mnt/ubtwo-data/research-shared/nse-filings/breakout-550/manifest.csv",
        "breakout-550-harvest",
        "the harvest's file list: the NSE archive URL each XBRL file can be re-fetched from",
    ),
    Input(
        "shareholding_csv", "recovered",
        "mnt/ubtwo-data/research-shared/nse-filings/breakout-550/shareholding.csv",
        "breakout-550-harvest",
        "the shareholding listing, cross-checked against the per-company files",
    ),
    Input(
        "breakouts", "recovered",
        "home/drylogics/secondmate/data/breakout-scan/breakouts.csv",
        "breakout-scan",
        "the 907 breakouts' range, depth, volume ratio and gains",
    ),
    Input(
        "breakouts_long", "recovered",
        "home/drylogics/secondmate/data/breakout-long-history/breakouts_long.csv",
        "breakout-long-history",
        "10,750 breakouts 2014-2025, held or not, against the Nifty",
    ),
    Input(
        "investigation", "recovered",
        "home/drylogics/secondmate/data/breakout-investigation-62/summary.csv",
        "breakout-investigation-62",
        "125 investigated breakouts: the persona gates' verdicts and the paper records",
    ),
    Input(
        "events", "recovered",
        "home/drylogics/secondmate/data/weighted-selection-breakout/events.csv",
        "weighted-selection-breakout",
        "every priced release of the 550: the label, the signs, the valuation and the windows",
    ),
    Input(
        "events_trailing_stop", "recovered",
        "home/drylogics/secondmate/data/breakout-trailing-stop/inputs/events.csv",
        "breakout-trailing-stop",
        "a copy of events.csv, checked and recorded as a duplicate",
    ),
    Input(
        "events_v5_weighted", "recovered",
        "home/drylogics/secondmate/data/results-reaction-18-v5/weighted/events.csv",
        "results-reaction-18-v5",
        "a column subset of events.csv, checked and recorded as a duplicate",
    ),
    Input(
        "events_weighted_model", "recovered",
        "home/drylogics/secondmate/data/weighted-selection-model/events.csv",
        "weighted-selection-model",
        "a column subset of events.csv, checked and recorded as a duplicate",
    ),
)

DUPLICATE_EVENT_COPIES = ("events_trailing_stop", "events_v5_weighted", "events_weighted_model")


class Inputs:
    """The two input trees, resolved to real paths and read on demand."""

    def __init__(self, staged: str | Path, recovered: str | Path) -> None:
        self.staged = Path(staged)
        self.recovered = Path(recovered)
        self._by_name = {i.name: i for i in INPUTS}

    def spec(self, name: str) -> Input:
        return self._by_name[name]

    def path(self, name: str) -> Path:
        spec = self.spec(name)
        root = self.staged if spec.tier == "staged" else self.recovered
        return root / spec.path

    def require_all(self) -> list[str]:
        """Every input that is not where it should be, so one message names them all."""
        return [
            f"{spec.name}: {self.path(spec.name)}"
            for spec in INPUTS
            if not spec.optional and not self.path(spec.name).exists()
        ]

    # --- readers ----------------------------------------------------------

    def json(self, name: str) -> Any:
        return json.loads(self.path(name).read_text(encoding="utf-8"))

    def rows(self, name: str) -> list[dict[str, str]]:
        with self.path(name).open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def shp_files(self) -> Iterator[tuple[str, Path]]:
        """The 515 per-company shareholding files, by symbol, in a fixed order.

        A `._<name>.json` sibling beside most of them is an AppleDouble left by an old transfer,
        not a filing, and is skipped by name rather than by trying to parse it.
        """
        directory = self.path("shp_dir")
        for file in sorted(directory.glob("*.json")):
            if file.name.startswith("._"):
                continue
            yield file.stem, file
