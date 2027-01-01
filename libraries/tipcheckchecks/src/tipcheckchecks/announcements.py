"""NSE's corporate announcements feed, read for one company, and the study's reading of an item.

The feed (`Online_announcements.xml`) holds NSE's latest announcements only: each copy fetched covers
from its oldest item to when it was built (its `lastBuildDate`, or the moment it was fetched if that
is earlier or the feed gives none), and nothing before. A copy with an item whose time cannot be read
covers nothing: that item could belong anywhere in it. So what this computer knows
about a company's announcements is the copies it holds, and the stretches of time they cover
(`coverage`) — a stretch between two copies that do not meet is not known.

An item names its company, not its symbol. It is matched the way results-reaction-18-v4 matched
them (`scripts/news.py`): by the symbol at the front of the attachment's file name
(`/corporate/NAZARA_12102026182751_...pdf`), else by the company's name normalised as the study
normalised it, against NSE's list of equities (`EQUITY_L.csv`) for the company's symbols and ISINs.

What an item is about is read by the study's own rules (`CATEGORIES`, `categorize`, `BAD`), unchanged,
so a "bad item" here is what the evidence pack's line counted.
"""

from __future__ import annotations

import csv
import io
import re
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MAX_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class Item:
    published_at: str  # ISO 8601, +05:30
    company: str  # the feed's title: the company's name as NSE writes it
    subject: str
    text: str  # the feed's description, subject included, as the study read it
    url: str


@dataclass(frozen=True)
class Feed:
    """One copy of the feed as read: its items, when NSE built it, and how many items had no
    readable time."""

    items: tuple[Item, ...]
    built: str | None = None
    unplaced: int = 0


@dataclass(frozen=True)
class Copy:
    """One fetched copy of the feed: its items and the stretch of time it covers."""

    source_id: int
    fetched_at: str
    items: tuple[Item, ...]
    built: str | None = None
    unplaced: int = 0

    @property
    def covers_from(self) -> str | None:
        """None when the copy covers nothing: no items, or one it could not place in time."""
        if self.unplaced:
            return None
        return min((i.published_at for i in self.items), default=None)

    @property
    def covers_to(self) -> str:
        """When the copy was built, or fetched if that is earlier or it gives no build time."""
        if self.built is not None and _at(self.built) < _at(self.fetched_at):
            return self.built
        return self.fetched_at


def looks_right(body: bytes) -> bool:
    head = body[:4096].lstrip(b"\xef\xbb\xbf").lstrip()
    return head.startswith((b"<rss", b"<?xml")) and b"<channel" in head


def equity_looks_right(body: bytes) -> bool:
    return body.lstrip(b"\xef\xbb\xbf").lstrip().upper().startswith(b"SYMBOL,NAME OF COMPANY")


def parse_feed(body: bytes) -> Feed | str:
    """The feed's items and build time, or a string saying why it could not be read."""
    if len(body) > MAX_BYTES:
        return "larger than any announcements feed"
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        return f"not XML ({exc})"
    items, unplaced = [], 0
    for node in root.iter("item"):
        when = (node.findtext("pubDate") or "").strip()
        try:
            published = datetime.strptime(when, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        except ValueError:
            unplaced += 1  # cannot be placed in any window, so the copy covers nothing
            continue
        text = " ".join((node.findtext("description") or "").split())
        subject = text.split("|SUBJECT:")[-1].strip() if "|SUBJECT:" in text else ""
        items.append(Item(published.isoformat(), " ".join((node.findtext("title") or "").split()),
                          subject, text, (node.findtext("link") or "").strip()))
    return Feed(tuple(items), _built(root.findtext("channel/lastBuildDate")), unplaced)


def _built(text: str | None) -> str | None:
    """The feed's `lastBuildDate` ("Mon, 21 Sep 2026 18:36:14 +0530") in IST; None when unreadable."""
    try:
        when = parsedate_to_datetime((text or "").strip())
    except (TypeError, ValueError):
        return None
    return when.astimezone(IST).isoformat() if when.tzinfo else None


def norm(name: str) -> str:
    """A company's name as the study compared it (results-reaction-18-v4 `scripts/news.py:20-23`)."""
    n = name.lower().replace("&", " and ")
    n = re.sub(r"\b(limited|ltd|the|company|co|india|private|pvt)\b\.?", " ", n)
    n = re.sub(r"[^a-z0-9]+", " ", n)
    return " ".join(n.split())


def company_names(body: bytes, symbols: list[str], isins: list[str]) -> set[str] | str:
    """The company's names in NSE's list of equities, normalised; a string saying why when the file
    is not that list."""
    rows = csv.DictReader(io.StringIO(body.decode("utf-8-sig", "replace")))
    header = [h.strip().upper() for h in rows.fieldnames or []]
    if "SYMBOL" not in header or "NAME OF COMPANY" not in header:
        return "the file has no SYMBOL or NAME OF COMPANY column"
    rows.fieldnames = header
    symbols_up, isins_up = {s.upper() for s in symbols}, {i.upper() for i in isins}
    names = set()
    for row in rows:
        if ((row.get("SYMBOL") or "").strip().upper() in symbols_up
                or (row.get("ISIN NUMBER") or "").strip().upper() in isins_up):
            name = norm(row.get("NAME OF COMPANY") or "")
            if name:
                names.add(name)
    return names


_FILE_SYMBOL = re.compile(r"/corporate/([A-Z0-9&\-]+?)_\d{8}")


def symbol_in_link(url: str) -> str | None:
    """The symbol at the front of an attachment's file name (`scripts/news.py:27-29`)."""
    m = _FILE_SYMBOL.search(url or "")
    return m.group(1) if m else None


def is_company(item: Item, symbols: set[str], names: set[str]) -> bool:
    return symbol_in_link(item.url) in symbols or norm(item.company) in names


# --- what an item is about: the study's rules (results-reaction-18-v4 `scripts/news.py:58-86`) ---

RESULTS_SUB = re.compile(r"financial result|outcome of board meeting|analyst|investor (meet|presentation)|con\. call|earnings call|press release|board meeting intimation|newspaper publication|integrated filing|trading window|declaration of nav|shareholders meeting|record date|dividend", re.I)
CATEGORIES = [
    ("pledge / encumbrance", re.compile(r"pledg|encumbranc", re.I), None),
    ("management exit: CEO/MD/CFO", re.compile(r"(resign\w*|cessation|ceased to be|step(s|ped)? down|relinquish\w*|transition)\W+(\w+\W+){0,12}(managing director|\bmd\b|\bceo\b|chief executive|chief financial|\bcfo\b|whole[- ]time director)|(managing director|\bmd\b|\bceo\b|chief executive|chief financial|\bcfo\b|whole[- ]time director)\W+(\w+\W+){0,12}(resign\w*|cessation|step(s|ped)? down|relinquish)", re.I), None),
    ("management exit: other director/KMP", re.compile(r"resign|cessation|ceased to be|step(s|ped)? down|relinquish", re.I), None),
    ("auditor exit", re.compile(r"auditor.{0,60}resign|resign.{0,80}auditor", re.I), None),
    ("regulatory / legal order (mostly tax orders)", re.compile(r"show[- ]cause|penalt|adjudicat|search (and|&) seizure|\braid|warning letter|import alert|form[- ]?483|demand order|tax demand|enforcement directorate|\bsfio\b|\bcbi\b|debar|suspension of|gst order|order passed|orders passed", re.I), re.compile(r"action|order|litigation|dispute", re.I)),
    ("guidance cut", re.compile(r"(lower|cut|reduc|revis\w* down|trim)\w*\W+(\w+\W+){0,4}guidance|guidance\W+(\w+\W+){0,4}(lower|cut|reduc|revis\w* down)", re.I), None),
    ("rating downgrade / negative outlook", re.compile(r"downgrad|negative outlook|watch with negative|outlook.{0,20}negative", re.I), re.compile(r"credit rating|rating", re.I)),
    ("exchange query on price/volume", re.compile(r"spurt in volume|price movement|clarification sought|significant movement in price", re.I), None),
]
BAD = frozenset({
    "management exit: CEO/MD/CFO", "auditor exit", "pledge / encumbrance", "rating downgrade / negative outlook",
    "guidance cut", "regulatory / legal order (mostly tax orders)",
    # The study's two others, read from sources this version does not: block and bulk deals, Upstox headlines.
    "bulk deals net selling", "negative headline (Upstox news)",
})
"""A "bad item" (results-reaction-18-v4 `scripts/v4tab.py:8`): what the evidence pack's line counted."""


def categorize(subject: str, title: str, text: str) -> list[str]:
    """What one announcement is about, as the study read an NSE item: its subject, its company and
    its description. The results filing itself, and the routine filings around it, are not news."""
    txt = subject + " " + title + " " + text
    if subject and RESULTS_SUB.search(subject) and not re.search(r"resign|pledg|downgrad", txt, re.I):
        return []
    cats: list[str] = []
    for name, rx, subj_rx in CATEGORIES:
        if not rx.search(txt):
            continue
        if subj_rx is not None and subject and not subj_rx.search(subject):
            continue
        if name.startswith("management exit") and subject and not re.search(r"resign|cessation|change in|management|director|kmp", subject, re.I):
            continue
        if name == "management exit: other director/KMP" and "management exit: CEO/MD/CFO" in cats:
            continue
        if name == "auditor exit" and subject and not re.search(r"auditor|resign|general", subject, re.I):
            continue
        cats.append(name)
    return sorted(set(cats))


def coverage(copies: list[Copy]) -> list[tuple[str, str]]:
    """The stretches of time the copies held cover, merged where one copy reaches back to the last.

    A copy covers from its oldest item to when it was built (`Copy.covers_to`). Two stretches that do
    not meet leave a gap between them that nothing here knows about."""
    spans = sorted((c.covers_from, c.covers_to) for c in copies if c.covers_from is not None)
    merged: list[list[str]] = []
    for start, end in spans:
        if merged and _at(start) <= _at(merged[-1][1]):
            if _at(end) > _at(merged[-1][1]):
                merged[-1][1] = end
        else:
            merged.append([start, end])
    return [(a, b) for a, b in merged]


def covered(spans: list[tuple[str, str]], start: datetime, end: datetime) -> bool:
    return any(_at(a) <= start and end <= _at(b) for a, b in spans)


def _at(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp).astimezone(IST)
