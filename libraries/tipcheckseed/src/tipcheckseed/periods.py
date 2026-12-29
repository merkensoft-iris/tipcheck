"""How long a period each results filing covers, and the filings where the harvest read it wrong.

The harvest took a filing's main reporting period as the quarter without checking its length, so
a half-year landed in the store as a quarter. `period_lengths.csv`, beside this file, lists every
filing whose period had to be settled, with its class and the evidence. The filing's own dates are
not enough on their own: 35 filings carry half-year dates over figures that are the quarter's.

| class | what the pack says |
|---|---|
| `half_year`, `full_year` | 6 or 12 months; the figures are that period's (context `ytd`) and the quarter's are `not_in_filing` |
| `quarter` | unchanged, and recorded as checked |
| `held_back` | no length and no figures: the file does not settle what they cover |

Every outcome is recorded with its reason, on the release's `results_quality` answer where there is
one and otherwise as a `source` row, because an `import_correction` hangs on an answer.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from . import normalise as nz

RULE = "period_length_from_filing/1"
LIST = Path(__file__).with_name("period_lengths.csv")
LOCATOR = "tipcheckseed/period_lengths.csv"

MONTHS: dict[str, int | None] = {"half_year": 6, "full_year": 12, "quarter": 3, "held_back": None}
_LONGER = {"half_year": "six months", "full_year": "twelve months"}

QUARTER_CONTEXTS: dict[str, int | None] = {
    "yes": 3,
    # The older template uses its main period without defining it. Of the 5,762 such rows, 5,318
    # state a quarter's dates among their facts. The other 444 (nearly all banks) state none: 442
    # are in line with their company's neighbouring quarters and stay quarters, two are listed
    # `held_back`.
    "assumed-OneD": 3,
    "": None,  # nothing was read from the filing, so there is no figure to label either
}


@dataclass(frozen=True)
class PeriodLength:
    """One listed filing: which it is, what its figures cover, and how that is known."""

    symbol: str
    period_end: str
    basis: str
    file: str
    cls: str
    dates_from: str
    dates_to: str
    evidence: str

    @property
    def name(self) -> str:
        return f"{self.symbol} {self.period_end} {self.basis}"

    @property
    def _dates(self) -> str:
        if not self.dates_from:
            return "the filing states no period"
        return f"the filing's own dates are {self.dates_from} to {self.dates_to}"

    @property
    def why(self) -> str:
        if self.cls in _LONGER:
            return (
                f"{self._dates}, and its figures cover those {_LONGER[self.cls]}: {self.evidence}. "
                "They were stored as the quarter's; they are kept as the longer period's, and the "
                "quarter's own figures are not in the filing"
            )
        if self.cls == "quarter":
            return f"{self._dates}, but its figures are the quarter's and stand: {self.evidence}"
        return f"what period these figures cover is not settled, so they are held back: {self.evidence}"

    @property
    def not_judged_because(self) -> str:
        """Why the study left the release without a verdict; it went by the filing's dates alone."""
        if self.cls == "quarter":
            return (
                "the study took this filing's dates for a half-year with no quarter figure, so it "
                "did not judge the release"
            )
        return "the filing has no figure for the quarter alone, so the study did not judge the release"

    def corrections(self, stored: dict[str, float]) -> list[dict[str, object]]:
        """One `import_correction` per figure, holding what was first imported."""
        kept = self.cls == "quarter"
        return [
            {
                "name": name,
                "action": "checked_unchanged" if kept else "held_back",
                "as_imported": value,
                "corrected": value if kept else None,
                "rule": RULE,
                "why": self.why,
                "evidence": json.dumps(
                    {"file": self.file, "dates_from": self.dates_from or None,
                     "dates_to": self.dates_to or None, "class": self.cls},
                    sort_keys=True, separators=(",", ":"),
                ),
                "source_ref": f"financials.csv {self.symbol} "
                              f"{nz.period_end_to_quarter(self.period_end)} {self.basis}",
            }
            for name, value in sorted(stored.items())
        ]


def months_of(quarter_context: str | None) -> int | None:
    """The length the harvest's `quarter_context` stands for. A value not known here is refused."""
    value = (quarter_context or "").strip()
    if value not in QUARTER_CONTEXTS:
        raise ValueError(
            f"quarter_context {value!r} is not one this builder knows "
            f"({', '.join(repr(k) for k in QUARTER_CONTEXTS)}): say what length it means first"
        )
    return QUARTER_CONTEXTS[value]


def read_list(path: Path) -> list[PeriodLength]:
    """The classified list, refused whole if a row is malformed or names a filing twice."""
    with path.open(newline="", encoding="utf-8") as handle:
        rows = [
            PeriodLength(
                r["symbol"], nz.iso_date(r["period_end"]), r["basis"], r["file"], r["class"],
                r["dates_from"], r["dates_to"], r["evidence"].strip(),
            )
            for r in csv.DictReader(handle)
        ]
    seen: set[str] = set()
    for row in rows:
        if row.cls not in MONTHS:
            raise ValueError(f"{path.name}: {row.name} has the unknown class {row.cls!r}")
        if not row.evidence:
            raise ValueError(f"{path.name}: {row.name} gives no evidence")
        if row.name in seen:
            raise ValueError(f"{path.name}: {row.name} is listed twice")
        seen.add(row.name)
    return rows
