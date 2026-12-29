"""Which Upstox instrument a company or a benchmark is, and the folder its raw answers go in."""

from __future__ import annotations

import re
import sqlite3

# The keys are stored exactly as Upstox spells them. Where each spelling was read is in the README.
NIFTYBEES = "NSE_EQ|INF204KB14I2"
NIFTY_50 = "NSE_INDEX|Nifty 50"

# The name a route uses -> the instrument.
BENCHMARKS = {"niftybees": NIFTYBEES, "nifty-50": NIFTY_50}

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
