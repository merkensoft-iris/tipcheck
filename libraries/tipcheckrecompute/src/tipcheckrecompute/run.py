"""Orchestrates the recompute against a store: resolves each symbol and filing already in it,
builds the answers, and writes them through `tipcheckstore.save_run` - the only writer.

A subject the method cannot answer is **not written**; it is only listed here, so the acceptance
rule ("the 12 two-period files and 407 file-less rows are listed, not guessed") holds without
putting a guess into `result`. The one exception is a subject whose current answer an earlier
recompute wrote: left alone, that answer would stay current, so it is replaced by one that says why
there is none. A study's answer, or the app's, is never replaced that way. A company with some
releases answered and some skipped gets a `partial` run with a reason naming how many releases and
why; a company with nothing to write gets no run at all and appears only in the report's unanswered
list.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from tipcheckstore import RunSpec, save_run

from .answers import (
    CARD_ORDER,
    CHECK_ID,
    MEASURE_DEFS,
    ORIGIN,
    PARAMS,
    STUDY_ID,
    TITLE,
    VERSION,
    build_answer,
    build_unanswered,
    subject_for,
)
from .direction import QuarterResult, compute_company
from .financials import FinancialsRow, group_by_symbol, held_back_periods, load_financials


@dataclass(frozen=True)
class Unanswered:
    symbol: str
    period_end: str
    basis: str
    status: str
    reason: str


@dataclass
class RecomputeReport:
    """What one recompute run did, for the status line and for the diagnostics file."""

    companies_seen: int = 0
    companies_recomputed: int = 0
    companies_unresolved: list[str] = field(default_factory=list)
    answered: int = 0
    withdrawn: int = 0  # an earlier recompute's answers, replaced by the reason there is none
    unanswered: list[Unanswered] = field(default_factory=list)

    @property
    def status_counts(self) -> Counter:
        return Counter(u.status for u in self.unanswered)

    def to_dict(self) -> dict:
        return {
            "companies_seen": self.companies_seen,
            "companies_recomputed": self.companies_recomputed,
            "companies_unresolved": sorted(self.companies_unresolved),
            "answered": self.answered,
            "withdrawn": self.withdrawn,
            "unanswered_by_status": dict(sorted(self.status_counts.items())),
            "unanswered": [
                {
                    "symbol": u.symbol,
                    "period_end": u.period_end,
                    "basis": u.basis,
                    "status": u.status,
                    "reason": u.reason,
                }
                for u in sorted(self.unanswered, key=lambda u: (u.symbol, u.period_end, u.basis))
            ],
        }


def ensure_check_def(conn: sqlite3.Connection) -> None:
    """Register the recompute's own version of `results_quality` beside the study's, if not there."""
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO check_def (check_id, version, title, card_order, params)"
            " VALUES (?,?,?,?,?)",
            (CHECK_ID, VERSION, TITLE, CARD_ORDER, PARAMS),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO measure_def (name, label, unit, check_id, description) VALUES (?,?,?,?,?)",
            [(name, label, unit, CHECK_ID, description) for name, label, unit, description in MEASURE_DEFS],
        )


def find_company_id(conn: sqlite3.Connection, symbol: str, as_of: str) -> int | None:
    """The company a financials.csv symbol names, by the alias valid on the release's own date."""
    row = conn.execute(
        "SELECT company_id FROM company_alias"
        " WHERE kind = 'nse_symbol' AND value = ?"
        "   AND (valid_from IS NULL OR valid_from <= ?)"
        "   AND (valid_to IS NULL OR valid_to > ?)"
        " ORDER BY valid_from DESC LIMIT 1",
        (symbol, as_of, as_of),
    ).fetchone()
    if row is not None:
        return int(row["company_id"])
    row = conn.execute(
        "SELECT company_id FROM company_alias WHERE kind = 'nse_symbol' AND value = ? LIMIT 1",
        (symbol,),
    ).fetchone()
    return int(row["company_id"]) if row is not None else None


def find_filing_id(conn: sqlite3.Connection, company_id: int, period_end, basis: str) -> int | None:
    row = conn.execute(
        "SELECT filing_id FROM filing"
        " WHERE company_id = ? AND kind = 'results' AND period_end = ? AND basis = ?",
        (company_id, period_end.isoformat(), basis),
    ).fetchone()
    return int(row["filing_id"]) if row is not None else None


def recompute_answered(
    conn: sqlite3.Connection, company_id: int, subject: str, check_id: str = CHECK_ID
) -> bool:
    """Whether the subject's current answer is one a recompute gave (step 1 alone or merged with
    step 5), not a study's, the app's or an already withdrawn one."""
    return conn.execute(
        "SELECT 1 FROM result r JOIN check_run c USING (run_id)"
        " WHERE r.company_id = ? AND r.check_id = ? AND r.subject = ? AND r.status = 'ok' AND c.origin = ?",
        (company_id, check_id, subject, ORIGIN),
    ).fetchone() is not None


def not_quarters(
    conn: sqlite3.Connection, company_id: int, rows: list[FinancialsRow]
) -> dict[tuple[str, str, date], int | None]:
    """The releases whose filing in the store does not cover one quarter, with the months it does
    (None: not settled). The store decides (docs/store.md, `period_length_from_filing/1`); a
    release with no figures, or no filing in the store, is not one of them."""
    months = {
        (row["period_end"], row["basis"]): row["period_months"]
        for row in conn.execute(
            "SELECT period_end, basis, period_months FROM filing WHERE company_id = ? AND kind = 'results'",
            (company_id,),
        )
    }
    return {
        (row.symbol, row.basis, row.period_end): months[row.period_end.isoformat(), row.basis]
        for row in rows
        if row.has_data and months.get((row.period_end.isoformat(), row.basis), 3) != 3
    }


def recompute_results_direction(
    conn: sqlite3.Connection, financials_path: str | Path, started_at: str
) -> RecomputeReport:
    """Run step 1 of design-report.md section 2.10 over every row of `financials.csv`."""
    rows = load_financials(financials_path)
    held_back = held_back_periods(rows)
    by_symbol = group_by_symbol(rows)

    ensure_check_def(conn)
    report = RecomputeReport(companies_seen=len(by_symbol))

    for symbol, symbol_rows in sorted(by_symbol.items()):
        as_of = max(r.period_end for r in symbol_rows).isoformat()
        company_id = find_company_id(conn, symbol, as_of)
        flagged = {} if company_id is None else not_quarters(conn, company_id, symbol_rows)
        quarters = compute_company(symbol_rows, held_back, flagged)
        if company_id is None:
            report.companies_unresolved.append(symbol)
            for result in quarters:
                report.unanswered.append(_unanswered(symbol, result, "no_filing_in_store", "symbol not found in the store"))
            continue

        answers = []
        withdrawn = 0
        skipped: list[tuple[QuarterResult, str, str]] = []
        for result in quarters:
            if not result.ok:
                skipped.append((result, result.status, result.reason or ""))
                if recompute_answered(conn, company_id, subject_for(result)):
                    filing_id = find_filing_id(conn, company_id, result.row.period_end, result.row.basis)
                    answers.append(build_unanswered(company_id, filing_id, result))
                    withdrawn += 1
                continue
            filing_id = find_filing_id(conn, company_id, result.row.period_end, result.row.basis)
            if filing_id is None:
                skipped.append((result, "no_filing_in_store", "no filing row in the store for this release"))
                continue
            base_filing_id = None
            if result.base_row is not None:
                base_filing_id = find_filing_id(conn, company_id, result.base_row.period_end, result.base_row.basis)
                if base_filing_id is None:
                    skipped.append(
                        (result, "no_filing_in_store", "no filing row in the store for the base release")
                    )
                    continue
            answers.append(build_answer(company_id, filing_id, base_filing_id, result))

        for result, status, reason in skipped:
            report.unanswered.append(_unanswered(symbol, result, status, reason))

        if not answers:
            continue

        run = RunSpec(
            company_id=company_id,
            check_id=CHECK_ID,
            version=VERSION,
            origin=ORIGIN,
            started_at=started_at,
            study_id=STUDY_ID,
            status="done" if not skipped else "partial",
            reason=_run_reason(skipped) if skipped else None,
            params=PARAMS,
        )
        outcome = save_run(conn, run, answers)
        if outcome.wrote:
            report.companies_recomputed += 1
        report.answered += outcome.wrote - withdrawn
        report.withdrawn += withdrawn

    return report


def _unanswered(symbol: str, result: QuarterResult, status: str, reason: str) -> Unanswered:
    return Unanswered(
        symbol=symbol,
        period_end=result.row.period_end.isoformat(),
        basis=result.row.basis,
        status=status,
        reason=reason,
    )


def _run_reason(skipped: list[tuple[QuarterResult, str, str]]) -> str:
    counts = Counter(status for _, status, _ in skipped)
    parts = ", ".join(f"{count} {status}" for status, count in sorted(counts.items()))
    return f"{len(skipped)} release(s) not recomputed: {parts}"
