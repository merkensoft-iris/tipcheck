"""The split and bonus factors the studies corrected their prices and share counts with.

Carried over from the study that worked them out — `results-reaction-18-v4/scripts/factors.py:15`,
where the same three actions sit in a module-level `CA` table — rather than re-derived here. NSE's
own corporate-action list on disk starts 1 August 2025 (`breakout-dividends/report.md:23`), so for
anything before that the studies hand-coded the actions they met, and these three are the ones the
15 companies' releases run across.

`factor_between` is the rule the import correction uses: a share count reported as of one date is
carried to a later date by multiplying it by every split or bonus with an ex-date in between.
"""

from __future__ import annotations

from dataclasses import dataclass

RULE = "share_count_from_shp/1"


@dataclass(frozen=True)
class Action:
    """One split or bonus: on `ex_date` the share count is multiplied by `factor`."""

    symbol: str
    ex_date: str
    factor: float
    kind: str  # split | bonus
    detail: str


# results-reaction-18-v4/scripts/factors.py:15 — `CA`, verbatim in substance:
#   CA = {("NAZARA", "2025-09-26"): 4.0, ("SHILPAMED", "2025-10-03"): 2.0,
#         ("KOTAKBANK", "2026-01-14"): 5.0}
# NAZARA's 4 is a 1:1 bonus and a split together on the same ex-date
# (`results-reaction-18-v2/report.md:58`, `breakout-fundamentals-125/list.md:251`).
HAND_CODED: tuple[Action, ...] = (
    Action("NAZARA", "2025-09-26", 4.0, "split", "1:1 bonus with a split on the same ex-date, x4"),
    Action("SHILPAMED", "2025-10-03", 2.0, "split", "x2"),
    Action("KOTAKBANK", "2026-01-14", 5.0, "split", "x5"),
)

# ISIN changes seen inside the studies' own data (`breakout-investigation-62/report.md:217`).
# They are corporate actions too: the company is the same, its outside identifier is not.
ISIN_CHANGES: tuple[tuple[str, str, str], ...] = (
    ("KOTAKBANK", "INE237A01028", "INE237A01036"),
    ("TFCILTD", "INE305A01015", "INE305A01023"),
    ("NAZARA", "INE418L01021", "INE418L01047"),
)


def factors_for(symbol: str) -> tuple[Action, ...]:
    return tuple(a for a in HAND_CODED if a.symbol == symbol)


def factor_between(symbol: str, after: str, upto: str) -> tuple[float, tuple[Action, ...]]:
    """The factor carrying a share count from just after `after` to `upto`, and what applied.

    An action exactly on `after` is already in that count and is not applied again; one exactly on
    `upto` is, because the count on that date is the post-action count.
    """
    applied = tuple(a for a in factors_for(symbol) if after < a.ex_date <= upto)
    factor = 1.0
    for action in applied:
        factor *= action.factor
    return factor, applied
