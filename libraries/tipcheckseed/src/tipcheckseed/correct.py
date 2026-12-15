"""Correcting the studies' valuations at import, and saying so in the record.

Sixteen of the 15 companies' releases were valued on a share count implied by dividing profit by
EPS. That is right when the EPS is for the same period and the same share base, and wrong when it
is not — NAZARA's July-September 2025 release reads a P/E of 29.0 that way, against 134.4 on the
count its own shareholding filing reports, because its 4:1 bonus-and-split had already happened.

The rule, `share_count_from_shp/1`: take the share count from the latest shareholding filing whose
as-of date is on or before the price date, and multiply it by any split or bonus with an ex-date
in between. Within 1% the study's number stands and the check is recorded as
`checked_unchanged`; outside it the share count, market value, P/E and P/B are corrected, and
EV/EBITDA and P/E-against-own-history are held back, because putting those right needs EBITDA, net
debt and a corrected P/E history that the study's row does not carry.

Every outcome is an `import_correction` row. Nothing is silently changed, and nothing is silently
left wrong.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from . import normalise as nz
from .factors import RULE, Action, factor_between

TOLERANCE = 0.01
"""Within 1% the study's own count stands: the difference is rounding, not a different share base."""

SCALES_WITH_SHARES = ("shares", "market_value", "pe", "pb")
"""What a share count being wrong scales directly: the count, the value, and the two ratios on it."""

HELD_BACK_WHEN_CORRECTED = ("ev_ebitda", "pe_vs_own_median")
"""What cannot be put right from the study's row: both need figures the row does not carry."""


@dataclass(frozen=True)
class ShareCount:
    """The share count a shareholding filing reports, carried to a later date."""

    shares: float
    as_of: str
    filed_shares: float
    actions: tuple[Action, ...]

    def evidence(self, symbol: str) -> str:
        return json.dumps(
            {
                "shareholding_filing": {"symbol": symbol, "as_of": self.as_of,
                                        "total_shares": self.filed_shares},
                "corporate_actions": [
                    {"ex_date": a.ex_date, "kind": a.kind, "factor": a.factor, "detail": a.detail}
                    for a in self.actions
                ],
            },
            sort_keys=True,
            separators=(",", ":"),
        )


class ShareCounts:
    """Total shares by symbol and date, read off the shareholding filings already loaded."""

    def __init__(self) -> None:
        self._filings: dict[str, list[tuple[str, str, float]]] = {}

    def add(self, symbol: str, as_of: str | None, broadcast: str | None, total_shares: float | None) -> None:
        if not symbol or not as_of or not total_shares:
            return
        # Ties on `as_of` go to the later broadcast, compared as a time, not as the study's text.
        filed_at = nz.ist_timestamp(broadcast) or ""
        self._filings.setdefault(symbol, []).append((as_of, filed_at, float(total_shares)))

    def at(self, symbol: str, on_date: str) -> ShareCount | None:
        """The count knowable on `on_date`: the latest filing as of that date, moved by any action."""
        candidates = [f for f in self._filings.get(symbol, ()) if f[0] <= on_date]
        if not candidates:
            return None
        as_of, _, filed = max(candidates)
        factor, actions = factor_between(symbol, as_of, on_date)
        return ShareCount(filed * factor, as_of, filed, actions)


@dataclass
class Corrected:
    """The measures as they should be stored, and the record of what changed."""

    values: dict[str, float | None]
    held_back: tuple[str, ...]
    corrections: list[dict[str, object]]


def correct_eps_implied(
    symbol: str,
    price_date: str | None,
    study_shares: float | None,
    values: dict[str, float | None],
    counts: ShareCounts,
    source_ref: str,
) -> Corrected:
    """Apply `share_count_from_shp/1` to one release the study valued on an EPS-implied count."""
    corrections: list[dict[str, object]] = []
    if not study_shares:
        return Corrected(dict(values), (), corrections)
    count = counts.at(symbol, price_date) if price_date is not None else None
    if count is None:
        held = tuple(n for n in SCALES_WITH_SHARES + HELD_BACK_WHEN_CORRECTED if values.get(n) is not None)
        why = (
            "no price date, so the EPS-implied share count could not be checked"
            if price_date is None
            else "no shareholding filing as of the price date, so the EPS-implied share count "
                 "could not be checked"
        )
        for name in held:
            corrections.append(_row(name, "held_back", values.get(name), None, source_ref, why, None))
        return Corrected(dict(values), held, corrections)

    ratio = count.shares / study_shares
    evidence = count.evidence(symbol)
    if abs(ratio - 1.0) <= TOLERANCE:
        corrections.append(
            _row(
                "shares", "checked_unchanged", study_shares, study_shares, source_ref,
                f"the shareholding filing as of {count.as_of} gives {count.shares:,.0f} shares, "
                f"within {TOLERANCE:.0%} of the study's EPS-implied {study_shares:,.0f}, so the "
                "study's valuation stands",
                evidence,
            )
        )
        return Corrected(dict(values), (), corrections)

    out = dict(values)
    for name in SCALES_WITH_SHARES:
        before = study_shares if name == "shares" else values.get(name)
        if before is None:
            continue
        after = count.shares if name == "shares" else before * ratio
        out[name] = after
        corrections.append(
            _row(
                name, "corrected", before, after, source_ref,
                f"the study priced this release on an EPS-implied {study_shares:,.0f} shares; the "
                f"shareholding filing as of {count.as_of} reports {count.filed_shares:,.0f}"
                + (
                    " and " + ", ".join(f"a {a.kind} on {a.ex_date} multiplies it by {a.factor:g}"
                                        for a in count.actions)
                    if count.actions else ""
                )
                + f", {count.shares:,.0f} on the price date — {ratio:.4g} times the study's count",
                evidence,
            )
        )
    held = tuple(n for n in HELD_BACK_WHEN_CORRECTED if values.get(n) is not None)
    for name in held:
        corrections.append(
            _row(
                name, "held_back", values.get(name), None, source_ref,
                "the share count this release was valued on was corrected, and this cannot be "
                "recomputed from the study's row: it needs EBITDA and net debt, or a corrected "
                "P/E history",
                evidence,
            )
        )
    return Corrected(out, held, corrections)


def hold_back_unpriced(
    values: dict[str, float | None], names: tuple[str, ...], source_ref: str, why: str
) -> Corrected:
    """A valuation whose price is not in the file cannot be checked at import, so it is held back.

    The 550's releases come from `events.csv`, which carries the valuation but not the close it was
    struck on. Their share counts therefore cannot be checked the way the 15 companies' were. They
    load `held_back` with that reason, and the recompute puts them right.
    """
    corrections = [
        _row(name, "held_back", values.get(name), None, source_ref, why, None)
        for name in names
        if values.get(name) is not None
    ]
    return Corrected(dict(values), tuple(c["name"] for c in corrections), corrections)


def _row(name, action, as_imported, corrected, source_ref, why, evidence) -> dict[str, object]:
    return {
        "name": name,
        "action": action,
        "as_imported": as_imported,
        "corrected": corrected,
        "rule": RULE,
        "why": why,
        "evidence": evidence,
        "source_ref": source_ref,
    }
