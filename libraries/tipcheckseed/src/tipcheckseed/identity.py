"""Who the company is, when every file names it differently.

The study files name a company by NSE symbol only; the breakout scan and Upstox key on ISIN; and
both change. There are 41 symbol renames in the shareholding set alone (PVR became PVRINOX), and
companies carry two ISINs across the loaded data (NAZARA's moved from INE418L01021 to
INE418L01047 at its split). So TipCheck keeps its own company id, and every outside identifier is
an alias with the span it was seen over.

Two identifiers are the same company when a file shows them together: a symbol and the ISIN
printed beside it, or the symbol a shareholding filing was filed under (`xbrl_symbol`) and the
symbol it is listed under today. Nothing else merges two companies — a shared name does not, and
neither does a guess.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class _Alias:
    kind: str
    value: str
    first_seen: str | None = None
    last_seen: str | None = None

    def saw(self, on_date: str | None) -> None:
        if on_date is None:
            return
        if self.first_seen is None or on_date < self.first_seen:
            self.first_seen = on_date
        if self.last_seen is None or on_date > self.last_seen:
            self.last_seen = on_date


@dataclass
class Company:
    """One company: the key the pack uses for it, and every identifier it has been seen under."""

    key: str
    aliases: list[_Alias] = field(default_factory=list)
    sector: str | None = None
    industry: str | None = None

    def symbols(self) -> list[_Alias]:
        return [a for a in self.aliases if a.kind == "nse_symbol"]

    def isins(self) -> list[_Alias]:
        return [a for a in self.aliases if a.kind == "isin"]


class CompanyRegister:
    """Collects every (symbol, ISIN) sighting, then resolves them into companies."""

    def __init__(self) -> None:
        self._parent: dict[tuple[str, str], tuple[str, str]] = {}
        self._alias: dict[tuple[str, str], _Alias] = {}
        self._sector: dict[str, tuple[str | None, str | None]] = {}
        self._resolved: dict[str, Company] | None = None
        self._key_of_root: dict[tuple[str, str], str] = {}

    # --- collecting -------------------------------------------------------

    def see_symbol(self, symbol: str | None, on_date: str | None = None) -> None:
        if symbol:
            self._touch("nse_symbol", symbol, on_date)

    def see_isin(self, symbol: str | None, isin: str | None, on_date: str | None = None) -> None:
        """A symbol and the ISIN printed beside it in the same row: one company, two names."""
        self.see_symbol(symbol, on_date)
        if not isin:
            return
        self._touch("isin", isin, on_date)
        if symbol:
            self._union(("nse_symbol", symbol), ("isin", isin))

    def see_rename(self, symbol: str, other_symbol: str, on_date: str | None = None) -> None:
        """Two symbols a filing shows as the same listing (`xbrl_symbol` beside `symbol`)."""
        self.see_symbol(symbol, on_date)
        self.see_symbol(other_symbol, on_date)
        self._union(("nse_symbol", symbol), ("nse_symbol", other_symbol))

    def see_sector(self, symbol: str, sector: str | None, industry: str | None) -> None:
        if symbol and (sector or industry):
            self._sector.setdefault(symbol, (sector, industry))

    # --- resolving --------------------------------------------------------

    def resolve(self) -> dict[str, Company]:
        """Group the sightings into companies. The key is the company's current symbol."""
        if self._resolved is not None:
            return self._resolved
        groups: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for node in sorted(self._parent):
            groups[self._find(node)].append(node)
        companies: dict[str, Company] = {}
        key_of_root: dict[tuple[str, str], str] = {}
        for root, members in sorted(groups.items()):
            aliases = [self._alias[node] for node in members]
            key = _current_symbol(aliases)
            if key in companies:  # two groups cannot claim one symbol: the union would have merged
                raise ValueError(f"two companies resolved to the same key {key!r}")
            company = Company(key=key, aliases=sorted(aliases, key=_alias_order))
            for alias in company.symbols():
                sector = self._sector.get(alias.value)
                if sector is not None:
                    company.sector, company.industry = sector
                    break
            companies[key] = company
            key_of_root[root] = key
        self._resolved = companies
        self._key_of_root = key_of_root
        return companies

    def key_for_symbol(self, symbol: str) -> str:
        return self._key_of(("nse_symbol", symbol))

    def key_for_isin(self, isin: str) -> str:
        return self._key_of(("isin", isin))

    def _key_of(self, node: tuple[str, str]) -> str:
        self.resolve()
        return self._key_of_root[self._find(node)]

    # --- union-find -------------------------------------------------------

    def _touch(self, kind: str, value: str, on_date: str | None) -> None:
        node = (kind, value)
        if node not in self._parent:
            self._parent[node] = node
            self._alias[node] = _Alias(kind, value)
        self._alias[node].saw(on_date)
        self._resolved = None

    def _find(self, node: tuple[str, str]) -> tuple[str, str]:
        if node not in self._parent:
            raise KeyError(node)
        while self._parent[node] != node:
            self._parent[node] = self._parent[self._parent[node]]
            node = self._parent[node]
        return node

    def _union(self, left: tuple[str, str], right: tuple[str, str]) -> None:
        a, b = self._find(left), self._find(right)
        if a != b:
            # Lowest node wins, so the grouping does not depend on the order the files were read.
            lo, hi = sorted((a, b))
            self._parent[hi] = lo
            self._resolved = None


def _current_symbol(aliases: list[_Alias]) -> str:
    """The symbol the company trades under now: the one seen latest, alphabetical on a tie."""
    symbols = [a for a in aliases if a.kind == "nse_symbol"]
    if not symbols:
        raise ValueError("a company with no symbol cannot be keyed")
    return max(symbols, key=lambda a: (a.last_seen or "", a.value)).value


def _alias_order(alias: _Alias) -> tuple[str, str, str]:
    return (alias.kind, alias.first_seen or "", alias.value)


def alias_rows(company: Company) -> list[dict[str, object]]:
    """Alias rows for the pack: dated, with `valid_to` empty on the one still current.

    "Still current" is per kind: the symbol and the ISIN last seen in the data each keep an open
    end, and the ones before them are closed at the date they were last seen.
    """
    rows: list[dict[str, object]] = []
    for kind in ("nse_symbol", "isin"):
        group = [a for a in company.aliases if a.kind == kind]
        if not group:
            continue
        current = max(group, key=lambda a: (a.last_seen or "", a.value))
        for alias in group:
            rows.append(
                {
                    "company_key": company.key,
                    "kind": alias.kind,
                    "value": alias.value,
                    "valid_from": alias.first_seen,
                    "valid_to": None if alias is current else alias.last_seen,
                    "source_key": None,
                }
            )
    return rows
