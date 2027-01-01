"""Step 6's read of one shareholding XBRL file: v5's `shp_parse.py`, the parse behind every
`shareholding` row the seed loaded, so a file read here gives the row the study would have given.

The SHP is SEBI's Reg 31 table, in NSE/BSE's `in-bse-shp` taxonomy. What is read:

- the **promoter row**: the context whose only dimension member is `CategoryOfShareholdersAxis =
  ShareholdingOfPromoterAndPromoterGroupMember` (no typed member: the category's total, not one named
  promoter); the **total row**: `ShareholdingPatternMember`;
- `NumberOfShares` at both, and the promoters' `ShareholdingAsAPercentageOfTotalNumberOfShares`;
- the promoters' encumbrance, in one of two families: to 2025, `PledgedOrEncumberedNumberOfShares`
  (pledged or otherwise encumbered, one number); from the 2025 taxonomies,
  `NumberOfSharesEncumbered` split into pledged, non-disposal undertaking and other (where only the
  split is filed, the whole is its sum);
- the declaration "whether any shares held by promoters are pledged or otherwise encumbered", in its
  old form or the new one per kind;
- `DateOfReport` (the `as_of` the share count rule reads) and the taxonomy the file names.

The encumbrance's status is never guessed: `number` where a number is filed at the promoter row,
`declared_none` (0 shares) where none is but the filing declares that no promoter share is
encumbered, `no_section` where there is neither.

The promoters' share is worked out from the two share counts, as the seed stores it; only a file
without them falls back to the filed percentage (written both as 33.98 and as 0.3398, stored as
percent).

No network, and nothing here writes but `fill`, which completes a `shareholding` row the seed could
only record as not read.
"""

from __future__ import annotations

import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass, fields
from pathlib import Path

METHOD = "results-reaction-18-v5 shp_parse.py (promoter and total rows, encumbrance, declaration)"

_XI = "{http://www.xbrl.org/2003/instance}"
_XD = "{http://xbrl.org/2006/xbrldi}"
_LINK = "{http://www.xbrl.org/2003/linkbase}"
_XLINK = "{http://www.w3.org/1999/xlink}"
_PROMOTER = "ShareholdingOfPromoterAndPromoterGroupMember"
_TOTAL = "ShareholdingPatternMember"
_NUMBERS = {
    "NumberOfShares", "ShareholdingAsAPercentageOfTotalNumberOfShares",
    "PledgedOrEncumberedNumberOfShares", "NumberOfSharesEncumbered",
    "NumberOfSharesEncumberedUnderPledged", "NumberOfSharesEncumberedUnderNonDisposalUndertaking",
    "NumberOfSharesEncumberedUnderOtherEncumbrances",
}
_ANY_FLAG = (  # the old declaration, for the promoter group first
    "WhetherAnySharesHeldByPromotersArePledgeOrOtherwiseEncumberedForPromoterAndPromoterGroup",
    "WhetherAnySharesHeldByPromotersArePledgeOrOtherwiseEncumbered",
)
_KIND_FLAGS = (  # the 2025 declarations, one per kind of encumbrance
    "WhetherAnySharesHeldByPromotersAreEncumberedUnderPledgedForPromoterAndPromoterGroup",
    "WhetherAnySharesHeldByPromotersAreEncumberedUnderNonDisposalUndertakingForPromoterAndPromoterGroup",
    "WhetherAnySharesHeldByPromotersAreEncumberedOtherThanByWayOfPledgeOrNDUForPromoterAndPromoterGroup",
)

UNREAD = ("no_file", "parse_error")
"""The `shareholding.enc_status` of a row whose file the seed did not read: only these are filled."""

COMPARED = ("as_of", "total_shares", "promoter_shares", "enc_status", "enc_shares")
"""What a file and the row the seed loaded for it must agree on (the promoters' share follows from
the two counts)."""


class NotShp(ValueError):
    """The file on disk is not a shareholding XBRL instance this method can read."""


@dataclass(frozen=True)
class ShpFile:
    """One file's reading, in the `shareholding` table's own columns and units."""

    as_of: str | None
    total_shares: float | None
    promoter_shares: float | None
    promoter_pct: float | None
    enc_status: str
    enc_shares: float | None
    pledge_shares: float | None
    ndu_shares: float | None
    other_enc_shares: float | None
    taxonomy: str | None


def _number(text: str | None) -> float | None:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def _as_percent(value: float | None) -> float | None:
    """A share written as 0.3398 is 33.98% written as a fraction (the seed's `as_percent`)."""
    if value is None:
        return None
    return value * 100.0 if 0.0 < value < 1.0 else value


def read_shp(path: str | Path) -> ShpFile:
    """Read one shareholding XBRL file. `NotShp` when it is not XML, or not an XBRL instance."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise NotShp(f"not XML: {exc}") from exc
    if root.tag != f"{_XI}xbrl":
        raise NotShp(f"the root element is {root.tag}, not an XBRL instance")
    category: dict[str | None, str] = {}
    for context in root.iter(f"{_XI}context"):
        explicit = [(m.text or "").strip().split(":")[-1] for m in context.iter(f"{_XD}explicitMember")]
        if len(explicit) == 1 and not list(context.iter(f"{_XD}typedMember")):
            category[context.get("id")] = explicit[0]
    promoter: dict[str, float | None] = {}
    total: dict[str, float | None] = {}
    flags: dict[str, str] = {}
    as_of = None
    for element in root:
        tag = element.tag.split("}")[-1]
        if tag in _NUMBERS:
            member = category.get(element.get("contextRef"))
            if member == _PROMOTER:
                promoter[tag] = _number(element.text)
            elif member == _TOTAL:
                total[tag] = _number(element.text)
        elif tag in _ANY_FLAG or tag in _KIND_FLAGS:
            flags[tag] = (element.text or "").strip().lower()
        elif tag == "DateOfReport":
            as_of = (element.text or "").strip() or None
    schema = root.find(f"{_LINK}schemaRef")
    href = schema.get(f"{_XLINK}href") if schema is not None else None

    pledged = ndu = other = None
    if "NumberOfSharesEncumbered" in promoter or "NumberOfSharesEncumberedUnderPledged" in promoter:
        encumbered = promoter.get("NumberOfSharesEncumbered")
        pledged = promoter.get("NumberOfSharesEncumberedUnderPledged")
        ndu = promoter.get("NumberOfSharesEncumberedUnderNonDisposalUndertaking")
        other = promoter.get("NumberOfSharesEncumberedUnderOtherEncumbrances")
        if encumbered is None and pledged is not None:
            encumbered = (pledged or 0) + (ndu or 0) + (other or 0)
    else:
        encumbered = promoter.get("PledgedOrEncumberedNumberOfShares")

    declared = next((flags[k] for k in _ANY_FLAG if k in flags), None)
    per_kind = [flags.get(k) for k in _KIND_FLAGS]
    if declared is None and any(flag is not None for flag in per_kind):
        declared = "true" if "true" in per_kind else "false"
    if encumbered is not None:
        status = "number"
    elif declared == "false":
        status, encumbered = "declared_none", 0.0
    else:
        status = "no_section"

    shares, held = total.get("NumberOfShares"), promoter.get("NumberOfShares")
    pct = 100.0 * held / shares if held is not None and shares else _as_percent(
        promoter.get("ShareholdingAsAPercentageOfTotalNumberOfShares"))
    return ShpFile(
        as_of=as_of, total_shares=shares, promoter_shares=held, promoter_pct=pct,
        enc_status=status, enc_shares=encumbered, pledge_shares=pledged, ndu_shares=ndu,
        other_enc_shares=other, taxonomy=href.rsplit("/", 1)[-1] if href else None,
    )


def disagreements(stored: sqlite3.Row, read: ShpFile) -> list[str]:
    """Where a row the seed read from this file differs from this reading of it, in words."""
    out = []
    for name in COMPARED:
        theirs, ours = stored[name], getattr(read, name)
        same = theirs == ours if not isinstance(ours, float) or theirs is None else abs(theirs - ours) < 0.5
        if not same:
            out.append(f"{name} {theirs!r} in the store, {ours!r} in the file")
    return out


def fill(conn: sqlite3.Connection, filing_id: int, read: ShpFile) -> bool:
    """Complete the `shareholding` row of a filing whose file the seed did not read (`UNREAD`).

    A row the seed read is never changed: the raw layers are append-only, and a file that disagrees
    with its row is the caller's to report. A promoters' share the file cannot give keeps the
    listing's, which the seed stored. True when the row was filled.
    """
    columns = [f.name for f in fields(ShpFile) if f.name != "promoter_pct"]
    with conn:
        cur = conn.execute(
            f"UPDATE shareholding SET {', '.join(f'{c} = ?' for c in columns)},"
            " promoter_pct = ifnull(?, promoter_pct)"
            f" WHERE filing_id = ? AND enc_status IN ({', '.join('?' for _ in UNREAD)})",
            [getattr(read, c) for c in columns] + [read.promoter_pct, filing_id, *UNREAD],
        )
    return cur.rowcount == 1
