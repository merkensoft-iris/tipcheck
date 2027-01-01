"""Which Upstox instrument a company or a benchmark is, and the folder its raw answers go in."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

# The keys are stored exactly as Upstox spells them. Where each spelling was read is in the README.
NIFTYBEES = "NSE_EQ|INF204KB14I2"
NIFTY_50 = "NSE_INDEX|Nifty 50"

NIFTYBEES_NAME = "NIFTYBEES (the Nifty 50 fund)"
"""What it is called wherever it stands for the Nifty: a fund that follows it, not the index."""


@dataclass(frozen=True)
class SectorIndex:
    """One of NSE's sector indices: the name its refresh route uses, Upstox's key, and its own name."""

    route: str
    key: str
    name: str


# The store's sector -> NSE's index of that sector. Only an index of the whole sector is here: a
# company in Capital Goods has none, and is told so rather than given the nearest one.
SECTOR_INDICES = {
    "Automobile and Auto Components": SectorIndex("nifty-auto", "NSE_INDEX|Nifty Auto", "Nifty Auto"),
    "Chemicals": SectorIndex("nifty-chemicals", "NSE_INDEX|Nifty Chemicals", "Nifty Chemicals"),
    "Consumer Durables": SectorIndex(
        "nifty-consumer-durables", "NSE_INDEX|NIFTY CONSR DURBL", "Nifty Consumer Durables"),
    "Fast Moving Consumer Goods": SectorIndex("nifty-fmcg", "NSE_INDEX|Nifty FMCG", "Nifty FMCG"),
    "Financial Services": SectorIndex(
        "nifty-financial-services", "NSE_INDEX|Nifty Fin Service", "Nifty Financial Services"),
    "Healthcare": SectorIndex("nifty-healthcare", "NSE_INDEX|NIFTY HEALTHCARE", "Nifty Healthcare"),
    "Information Technology": SectorIndex("nifty-it", "NSE_INDEX|Nifty IT", "Nifty IT"),
    "Media Entertainment & Publication": SectorIndex("nifty-media", "NSE_INDEX|Nifty Media", "Nifty Media"),
    "Metals & Mining": SectorIndex("nifty-metal", "NSE_INDEX|Nifty Metal", "Nifty Metal"),
    "Oil Gas & Consumable Fuels": SectorIndex(
        "nifty-oil-and-gas", "NSE_INDEX|NIFTY OIL AND GAS", "Nifty Oil & Gas"),
    "Realty": SectorIndex("nifty-realty", "NSE_INDEX|Nifty Realty", "Nifty Realty"),
}

# The name a route uses -> the instrument.
BENCHMARKS = {
    "niftybees": NIFTYBEES, "nifty-50": NIFTY_50, **{index.route: index.key for index in SECTOR_INDICES.values()},
}

_ISIN = re.compile(r"IN[A-Z0-9]{10}")
_KEY = re.compile(r"NSE_EQ\|IN[A-Z0-9]{10}|NSE_INDEX\|[A-Za-z0-9]+(?: [A-Za-z0-9]+)*")


def check_key(instrument_key: str) -> str:
    """The key itself, or ValueError. Only the two segments TipCheck reads are taken."""
    if not _KEY.fullmatch(instrument_key):
        raise ValueError("not an NSE_EQ|<ISIN> or NSE_INDEX|<name> instrument key")
    return instrument_key


def folder_name(instrument_key: str) -> str:
    """The key as a folder name: `|` and spaces become `_`.

    `NSE_EQ|INE418L01047` -> `NSE_EQ_INE418L01047`; `NSE_INDEX|Nifty 50` -> `NSE_INDEX_Nifty_50`.
    A key this package takes has no `_` after its segment, so two keys never share a folder.
    """
    return check_key(instrument_key).replace("|", "_").replace(" ", "_")


def company_instrument(conn: sqlite3.Connection, company_id: int) -> str | None:
    """The key of the company's current ISIN (the alias with no `valid_to`), or None without one.

    An ISIN re-issued on a split is a new instrument with a series of its own: the old ISIN's
    series is neither continued nor superseded by it.
    """
    row = conn.execute(
        "SELECT value FROM company_alias WHERE company_id = ? AND kind = 'isin'"
        " AND valid_to IS NULL ORDER BY valid_from DESC, value LIMIT 1",
        (company_id,),
    ).fetchone()
    if row is None or not _ISIN.fullmatch(row["value"]):
        return None
    return f"NSE_EQ|{row['value']}"


def company_sector(conn: sqlite3.Connection, company_id: int) -> tuple[str | None, SectorIndex | None]:
    """The sector the store holds for the company, and NSE's index of it; None for either it has not."""
    row = conn.execute("SELECT sector FROM company WHERE company_id = ?", (company_id,)).fetchone()
    sector = row["sector"] if row is not None else None
    if not sector or sector == "unmapped":  # the studies' own word for a company they gave no sector
        return None, None
    return sector, SECTOR_INDICES.get(sector.replace(",", ""))  # NSE writes two of them with commas


def no_sector_index(sector: str | None) -> str:
    """Why `company_sector` found no index, in words."""
    if sector is None:
        return "the store holds no sector for this company"
    return f"no NSE index of its whole sector, {sector}, is followed here"
