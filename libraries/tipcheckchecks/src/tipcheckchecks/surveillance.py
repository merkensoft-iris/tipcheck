"""NSE's surveillance file, `REG1_IND<DDMMYY>.csv`, read for one company.

One row per symbol: its series and NSE's stages and indicators. A stage column holds `100` for "not
applicable" and any other whole number for the stage it is at, `0` included (GSM stage 0); a blank is
not applicable too. The file is published the evening of the session it is named for and carries the
next session's state (the layout and that mapping were read off 191 of these files by
trader-essence's `news/edge/sources/nse_reference`, 1 Jan - 12 Oct 2026).

Columns are found by name. A file without the symbol column, or without one of the surveillance
stages read here, is not this file, and is read as nothing rather than guessed past. So is the
company's own row when a cell read here is missing (a row cut short) or is not a whole number: the
reason is said, and no stage is read as "none" from it.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

NOT_APPLICABLE = 100

STAGES = {
    "GSM": "GSM",
    "Long_Term_Additional_Surveillance_Measure (Long Term ASM)": "long-term ASM",
    "Short_Term_Additional_Surveillance_Measure (Short Term ASM)": "short-term ASM",
    "ESM": "ESM",
    "Insolvency_Resolution_Process(IRP)": "insolvency resolution",
}
"""The surveillance lists, by NSE's header, with the words the card uses. A stage here flags the
company."""

INDICATORS = {
    "Default": "a default",
    "ICA": "an inter-creditor agreement",
    "Pledge": "promoter pledge",
    "Total Pledge": "total pledge",
    "The Overall encumbered share in the scrip is more than 50 Percent.": "over 50% of the shares encumbered",
    "Under BZ/SZ Series": "moved to the BZ/SZ series",
    "Company has failed to pay Annual listing fee": "annual listing fee not paid",
    "Loss making": "loss making",
    "Unsolicited_SMS": "named in unsolicited SMS tips",
    "Social Media Platforms": "named on social media platforms",
    "Less than 100 unique PAN traded in previous 30 days": "fewer than 100 traders in 30 days",
}
"""NSE's other indicators, said beside the stages and not counted as a surveillance flag. NSE's
price-movement and valuation columns are left out: the report's other cards read price and value."""


@dataclass(frozen=True)
class Reading:
    """One symbol's line in one file: the stages it is at and the indicators set on it."""

    symbol: str
    series: str
    stages: tuple[tuple[str, int], ...]
    indicators: tuple[str, ...]

    @property
    def stage_words(self) -> str:
        return "; ".join(f"{name} stage {stage}" for name, stage in self.stages) or "none"

    @property
    def indicator_words(self) -> str:
        return "; ".join(self.indicators) or "none"


def looks_right(body: bytes) -> bool:
    return body.lstrip(b"\xef\xbb\xbf").lstrip().startswith(b"ScripCode,Symbol")


class Unreadable(ValueError):
    """A cell read here that is missing, or is not a whole number."""


def _stage(raw: str | None, column: str) -> int | None:
    """The stage a cell holds; None for not applicable (100, or blank)."""
    if raw is None:
        raise Unreadable(f"the row is cut short before {column!r}")
    text = raw.strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        raise Unreadable(f"{column!r} holds {text[:40]!r}, not a number") from None
    if value != int(value):
        raise Unreadable(f"{column!r} holds {text[:40]!r}, not a whole number")
    return None if int(value) == NOT_APPLICABLE else int(value)


def read(body: bytes, symbols: list[str]) -> Reading | None | str:
    """The first of `symbols` the file lists; None when it lists none of them; a string saying why
    when the file is not the surveillance file, or the company's row in it cannot be read."""
    text = body.decode("utf-8-sig", "replace")
    rows = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in rows.fieldnames or []]
    missing = [h for h in ("Symbol", "Series", *STAGES) if h not in header]
    if missing:
        return f"the file has no column {missing[0]!r}"
    rows.fieldnames = header
    wanted = [s.upper() for s in symbols]
    found: dict[str, Reading] = {}
    for row in rows:
        symbol = (row.get("Symbol") or "").strip().upper()
        if symbol not in wanted or symbol in found:
            continue
        try:
            stages = tuple((name, s) for h, name in STAGES.items() if (s := _stage(row.get(h), h)) is not None)
            indicators = tuple(words for h, words in INDICATORS.items()
                               if h in header and _stage(row.get(h), h) is not None)
        except Unreadable as exc:
            return f"{symbol}'s row cannot be read: {exc}"
        found[symbol] = Reading(symbol, (row.get("Series") or "").strip(), stages, indicators)
    return next((found[s] for s in wanted if s in found), None)
