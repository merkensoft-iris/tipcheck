"""Recompute step 6 (design-report.md section 2.10): the v5 pledge method.

Input is only what is already in the store: the `filing` and `shareholding` tables a seed load or
a filings pull put there. No network call, and no other file. Output is the `shareholding` check's
five measures (`measure_def` already names them; the seed never wrote a `result` for them, so this
is the first thing that does): `promoter_pct`, `promoter_change`, `encumbered_pct_of_promoter`,
`encumbered_pct_of_all`, `encumbered_change`.

A subject is one quarter-end shareholding filing, `shp/<period_end>`, the same grain
`tipcheckstore.read.card_shareholding` reads at render time; the two must pick the same filing
when more than one covers a quarter (16 company-quarters were filed twice, and a revision sits
beside its original), so this module keys a quarter the same way: the latest-broadcast filing for
it.

A subject the recompute cannot answer is not written (design-report.md section 2.10): a filing with
no XBRL file, or one whose encumbrance section could not be parsed, leaves the study's answer
current, and the company's run records `partial` with each such category and its count as the
reason. A company with no quarter-end shareholding filing in the store (only the 1,010
off-quarter-end ones docs/store.md names) has no subject to answer at all, so it has nothing for
`save_run` to write; `recompute_all` reports which companies that was.

The app runs the same method for the company the user picks (`libraries/tipcheckchecks`, card 3),
through `company_answers`: there a subject is answered only once its own file has been read, and
the file is one of the answer's inputs.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from tipcheckstore.save import Answer, Measure, RunOutcome, RunSpec, save_run

CHECK_ID = "shareholding"
STUDY_ID = "recompute:v3v4"
VERSION = "recompute-v3v4/1"
TITLE = "Who owns it, and what is pledged"
CARD_ORDER = 3
PARAMS = "{}"

_IST = timezone(timedelta(hours=5, minutes=30))
_QUARTER_END_SUFFIXES = ("03-31", "06-30", "09-30", "12-31")

_ENC_STATUS_MEASURE = {
    # enc_status -> (status, reason), for the two encumbered-share measures.
    "no_section": ("not_in_filing", "no encumbrance section in this filing"),
    "no_file": ("unavailable", "no XBRL file for this shareholding filing"),
    "parse_error": ("not_measured", "the encumbrance section could not be parsed"),
}

_UNANSWERABLE = {
    # enc_status -> the category a left-out subject is counted under in the run's reason.
    "no_file": "no XBRL file",
    "parse_error": "encumbrance section could not be parsed",
}
NO_QUARTER_END = "no quarter-end shareholding filing"


def now_ist() -> str:
    return datetime.now(_IST).isoformat(timespec="seconds")


def ensure_check_def(conn: sqlite3.Connection) -> None:
    """Register this recompute's check_def row; `save_run` requires one to exist first."""
    conn.execute(
        "INSERT OR IGNORE INTO check_def (check_id, version, title, card_order, params)"
        " VALUES (?,?,?,?,?)",
        (CHECK_ID, VERSION, TITLE, CARD_ORDER, PARAMS),
    )


def _is_quarter_end(period_end: str) -> bool:
    return period_end[5:] in _QUARTER_END_SUFFIXES


@dataclass(frozen=True)
class _Filing:
    filing_id: int
    period_end: str
    total_shares: float | None
    promoter_shares: float | None
    promoter_pct: float | None
    enc_status: str
    enc_shares: float | None


def _canonical_filings(conn: sqlite3.Connection, company_id: int) -> list[_Filing]:
    """One filing per quarter end, the way `card_shareholding` picks it: latest broadcast wins."""
    rows = conn.execute(
        "SELECT f.filing_id, f.period_end, f.broadcast_at, s.total_shares, s.promoter_shares,"
        " s.promoter_pct, s.enc_status, s.enc_shares"
        "  FROM filing f JOIN shareholding s USING (filing_id)"
        " WHERE f.company_id = ? AND f.kind = 'shareholding'"
        " ORDER BY f.period_end, f.broadcast_at, f.filing_id",
        (company_id,),
    ).fetchall()
    by_period: dict[str, sqlite3.Row] = {}
    for row in rows:
        if _is_quarter_end(row["period_end"]):
            by_period[row["period_end"]] = row  # later in ORDER BY overwrites: latest broadcast
    return [
        _Filing(
            filing_id=row["filing_id"],
            period_end=period_end,
            total_shares=row["total_shares"],
            promoter_shares=row["promoter_shares"],
            promoter_pct=row["promoter_pct"],
            enc_status=row["enc_status"],
            enc_shares=row["enc_shares"],
        )
        for period_end, row in sorted(by_period.items())
    ]


def _pct(top: float | None, bottom: float | None) -> float | None:
    if top is None or not bottom:
        return None
    return 100.0 * top / bottom


def _promoter_pct_measure(filing: _Filing) -> Measure:
    if filing.promoter_pct is None:
        return Measure(
            "promoter_pct", status="not_in_filing",
            reason="promoter holding is not in this filing",
        )
    return Measure("promoter_pct", value=filing.promoter_pct)


def _encumbered_measures(filing: _Filing) -> tuple[Measure, Measure]:
    """`encumbered_pct_of_promoter` and `encumbered_pct_of_all`, read by `enc_status`.

    `number` divides `enc_shares`, the filing's whole promoter encumbrance as the v5 method
    counts it: pledged shares, shares under a non-disposal undertaking and any other encumbrance
    together, not `pledge_shares` alone. A filing whose encumbrance is all or partly a
    non-disposal undertaking is counted in full. `declared_none` is a reported zero, not a
    missing number, so it is `ok` at 0.0 rather than any of the not-there statuses. Anything else
    keeps the closed status vocabulary's own reason instead of guessing a number that is not there.
    """
    if filing.enc_status == "declared_none":
        return (
            Measure("encumbered_pct_of_promoter", value=0.0),
            Measure("encumbered_pct_of_all", value=0.0),
        )
    if filing.enc_status == "number":
        of_promoter = _pct(filing.enc_shares, filing.promoter_shares)
        of_all = _pct(filing.enc_shares, filing.total_shares)
        return (
            Measure(
                "encumbered_pct_of_promoter", value=of_promoter,
                status="ok" if of_promoter is not None else "not_in_filing",
                reason=None if of_promoter is not None else "no promoter share count in this filing",
            ),
            Measure(
                "encumbered_pct_of_all", value=of_all,
                status="ok" if of_all is not None else "not_in_filing",
                reason=None if of_all is not None else "no total share count in this filing",
            ),
        )
    status, reason = _ENC_STATUS_MEASURE.get(filing.enc_status, ("not_measured", filing.enc_status))
    return (
        Measure("encumbered_pct_of_promoter", status=status, reason=reason),
        Measure("encumbered_pct_of_all", status=status, reason=reason),
    )


def _change_measure(name: str, current: Measure, previous: Measure | None) -> Measure:
    """The change on the previous filing, in percentage points. Only an `ok` pair can subtract."""
    if previous is None:
        return Measure(name, status="not_measured", reason="no earlier shareholding filing for this company")
    if current.status != "ok":
        return Measure(name, status=current.status, reason=current.reason)
    if previous.status != "ok":
        return Measure(
            name, status=previous.status,
            reason=f"the previous filing's figure is {previous.status}"
            + (f": {previous.reason}" if previous.reason else ""),
        )
    return Measure(name, value=current.value - previous.value)


def _answer_for(
    company_id: int, filing: _Filing, previous_filing: _Filing | None,
    previous_promoter: Measure | None, previous_of_all: Measure | None,
    files: tuple[int, ...] = (),
) -> tuple[Answer, Measure, Measure]:
    promoter = _promoter_pct_measure(filing)
    of_promoter, of_all = _encumbered_measures(filing)
    promoter_change = _change_measure("promoter_change", promoter, previous_promoter)
    encumbered_change = _change_measure("encumbered_change", of_all, previous_of_all)
    inputs: list[tuple[str, int]] = [("filing", filing.filing_id)]
    if previous_filing is not None:
        inputs.append(("filing", previous_filing.filing_id))
    inputs.extend(("source", source_id) for source_id in files)
    answer = Answer(
        company_id=company_id, check_id=CHECK_ID, subject=f"shp/{filing.period_end}",
        subject_date=filing.period_end, status="ok",
        measures=[promoter, of_promoter, of_all, promoter_change, encumbered_change],
        inputs=inputs,
    )
    return answer, promoter, of_all


def _reason(left_out: Counter[str]) -> str | None:
    if not left_out:
        return None
    return "not written: " + "; ".join(f"{category}: {n}" for category, n in sorted(left_out.items()))


def company_answers(
    conn: sqlite3.Connection, company_id: int, *,
    since: str | None = None,
    file_of: Callable[[int], int | str] | None = None,
) -> tuple[list[Answer], Counter[str]] | None:
    """The method for one company: its answerable subjects, and the left-out ones counted by category.
    `None` when it has no quarter-end filing at all.

    `since` answers only the quarters from that date; an earlier filing is still the one the first of
    them is compared with. `file_of(filing_id)` is the `source` row of the file a filing was read
    from, which the answer then names as an input (for the filing compared with too), or, in words,
    why it has not been read, and the subject is left out under that category."""
    filings = _canonical_filings(conn, company_id)
    if not filings:
        return None
    answers: list[Answer] = []
    left_out: Counter[str] = Counter()
    previous_filing: _Filing | None = None
    previous_promoter: Measure | None = None
    previous_of_all: Measure | None = None
    previous_file: int | str | None = None
    for filing in filings:
        file = file_of(filing.filing_id) if file_of is not None else None
        read = tuple(f for f in (file, previous_file) if isinstance(f, int))
        answer, promoter, of_all = _answer_for(
            company_id, filing, previous_filing, previous_promoter, previous_of_all, read,
        )
        if since is not None and filing.period_end < since:
            pass  # compared with, not answered
        elif filing.enc_status in _UNANSWERABLE:
            left_out[_UNANSWERABLE[filing.enc_status]] += 1
        elif isinstance(file, str):
            left_out[file] += 1
        else:
            answers.append(answer)
        previous_filing, previous_promoter, previous_of_all, previous_file = filing, promoter, of_all, file
    return answers, left_out


def _save(
    conn: sqlite3.Connection, company_id: int, answers: list[Answer], left_out: Counter[str],
    started_at: str,
) -> RunOutcome:
    ensure_check_def(conn)
    run = RunSpec(
        company_id=company_id, check_id=CHECK_ID, version=VERSION, origin="recomputed",
        started_at=started_at, study_id=STUDY_ID, status="partial" if left_out else "done",
        reason=_reason(left_out), params=PARAMS,
    )
    return save_run(conn, run, answers)


def recompute_company(
    conn: sqlite3.Connection, company_id: int, *, started_at: str | None = None,
) -> RunOutcome | None:
    """Recompute one company's pledge measures. `None` when it has no quarter-end filing at all."""
    found = company_answers(conn, company_id)
    if found is None:
        return None
    answers, left_out = found
    return _save(conn, company_id, answers, left_out, started_at or now_ist())


@dataclass(frozen=True)
class RecomputeSummary:
    """What a full pass over the store did, company by company.

    `companies_with_no_quarter_end_filing` lists every company this pass found at least one
    shareholding filing for but no *quarter-end* one to key a subject on (the off-quarter-end
    1,010 filings docs/store.md names) — it was not written because it has no subject, not
    because it failed to answer one.

    `left_out` counts every subject not written, by the category its run's reason names, plus
    each company with no quarter-end filing under `NO_QUARTER_END`.
    """

    companies_run: int
    companies_with_no_quarter_end_filing: list[int]
    added: int
    overwritten: int
    kept: int
    skipped: int
    left_out: dict[str, int]


def recompute_all(conn: sqlite3.Connection, *, started_at: str | None = None) -> RecomputeSummary:
    """Every company in the store with a shareholding filing. Nothing else fetches or reads."""
    started_at = started_at or now_ist()
    company_ids = [
        row["company_id"]
        for row in conn.execute(
            "SELECT DISTINCT company_id FROM filing WHERE kind = 'shareholding' ORDER BY company_id"
        )
    ]
    companies_run = 0
    no_quarter_end: list[int] = []
    left_out: Counter[str] = Counter()
    added = overwritten = kept = skipped = 0
    for company_id in company_ids:
        found = company_answers(conn, company_id)
        if found is None:
            no_quarter_end.append(company_id)
            left_out[NO_QUARTER_END] += 1
            continue
        answers, company_left_out = found
        left_out.update(company_left_out)
        outcome = _save(conn, company_id, answers, company_left_out, started_at)
        companies_run += 1
        added += outcome.added
        overwritten += outcome.overwritten
        kept += outcome.kept
        skipped += outcome.skipped
    return RecomputeSummary(
        companies_run, no_quarter_end, added, overwritten, kept, skipped, dict(left_out),
    )
