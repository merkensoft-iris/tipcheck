"""The save routine and the run log: the only writer of answers in TipCheck.

An answer is one check's reading of one *subject* of one company — a quarter's release, a
breakout, a shareholding filing, or the company itself. The captain's rule is that the store
updates incrementally and every card shows its latest run with history inside it, so this module
is where that rule lives (docs/store.md "How a re-run updates the store" states it in words):

1. the subject's **inputs digest** is a sha256 over the ids and content fingerprints of the
   filings, price series and sources the check read for it, plus the check's `params`;
2. same version and same digest: **nothing is written** — the cache hit;
3. no answer yet for the subject: it is **added**, and older subjects are untouched;
4. the digest changed for any other reason: the answer is **overwritten in place**, because what
   it replaced was "not yet", not a different answer;
5. the prior answer is **kept** in `result_superseded` first, and only for three reasons — a new
   check version, a restatement, or a corporate-action adjustment to the prices;
6. a run that wrote something, or that is not `done` (`partial`, `cant_run`, `failed`), is **one
   `check_run` row** with its counts, status and reason; a `done` run that found nothing new writes
   no row and only moves `last_checked_at` on the latest one, whatever its reason says.

Nothing else in TipCheck may write `result`, `measure`, `result_input`, `result_superseded` or
`check_run`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from typing import Iterable, Sequence

STATUSES = (
    "ok",
    "not_measured",
    "too_recent",
    "held_back",
    "not_in_filing",
    "not_applicable",
    "not_computed",
    "unavailable",
    "before_price_history",
)
"""The closed status vocabulary. A number that is not there says which kind of not-there it is;
it is never 0 and never an empty string."""

INPUT_KINDS = ("source", "filing", "series", "result")
SUPERSEDE_REASONS = ("check_version", "restatement", "ca_adjustment")


@dataclass(frozen=True)
class Measure:
    """One number (or one word) an answer reports."""

    name: str
    value: float | None = None
    text: str | None = None
    status: str = "ok"
    reason: str | None = None


@dataclass(frozen=True)
class Correction:
    """What the one-time import changed about a number it read, and why (`import_correction`)."""

    name: str
    action: str  # corrected | held_back | checked_unchanged
    rule: str
    why: str
    source_ref: str
    as_imported: float | None = None
    corrected: float | None = None
    evidence: str | None = None  # JSON


@dataclass(frozen=True)
class Answer:
    """One check's current answer for one subject."""

    company_id: int
    check_id: str
    subject: str
    subject_date: str | None = None
    code: str | None = None
    text: str | None = None
    status: str = "ok"
    reason: str | None = None
    measures: Sequence[Measure] = ()
    inputs: Sequence[tuple[str, int]] = ()
    corrections: Sequence[Correction] = ()
    computed_at: str | None = None  # defaults to the run's started_at


@dataclass(frozen=True)
class RunSpec:
    """One run of one check for one company: what is about to be written, and by whom."""

    company_id: int
    check_id: str
    version: str
    origin: str  # study_import | recomputed | app
    started_at: str
    study_id: str | None = None
    status: str = "done"
    reason: str | None = None
    data_as_of: str | None = None
    finished_at: str | None = None
    params: str | None = None  # the check's params JSON; folded into every digest


@dataclass(frozen=True)
class RunOutcome:
    """What a run did. `run_id` is None when a `done` run found nothing new and so wrote no row."""

    run_id: int | None
    added: int = 0
    overwritten: int = 0
    kept: int = 0
    skipped: int = 0

    @property
    def wrote(self) -> int:
        return self.added + self.overwritten + self.kept


@dataclass
class _Plan:
    answer: Answer
    digest: str
    existing: sqlite3.Row | None
    action: str  # add | overwrite | keep | skip
    why: str | None = None
    cause_ref: str | None = None


def inputs_digest(
    conn: sqlite3.Connection,
    check_id: str,
    subject: str,
    inputs: Iterable[tuple[str, int]],
    params: str | None,
) -> str:
    """The cache key for one subject: its inputs, by id and content, plus the check's params."""
    material = {
        "check": check_id,
        "subject": subject,
        "params": params or "",
        "inputs": sorted(
            [kind, ref, _fingerprint(conn, kind, ref)] for kind, ref in inputs
        ),
    }
    blob = json.dumps(material, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _fingerprint(conn: sqlite3.Connection, kind: str, ref: int) -> str:
    """What the input *contained*, so a restated filing or a re-pulled series is a new digest."""
    if kind not in INPUT_KINDS:
        raise ValueError(f"unknown result_input kind {kind!r}")
    if kind == "source":
        row = conn.execute(
            "SELECT ifnull(sha256, '') || '|' || outcome AS fp FROM source WHERE source_id = ?",
            (ref,),
        ).fetchone()
    elif kind == "filing":
        row = conn.execute(
            "SELECT f.revision || '|' || ifnull(s.sha256, '') AS fp "
            "FROM filing f JOIN source s USING (source_id) WHERE f.filing_id = ?",
            (ref,),
        ).fetchone()
    elif kind == "series":
        row = conn.execute(
            "SELECT adjustment || '|' || fetched_at AS fp FROM price_series WHERE series_id = ?",
            (ref,),
        ).fetchone()
    else:  # result
        row = conn.execute(
            "SELECT version || '|' || inputs_digest AS fp FROM result WHERE result_id = ?",
            (ref,),
        ).fetchone()
    if row is None:
        raise ValueError(f"{kind} {ref} is not in the store, so no answer may claim to have read it")
    return row["fp"]


def save_run(
    conn: sqlite3.Connection, run: RunSpec, answers: Iterable[Answer]
) -> RunOutcome:
    """Apply one run's answers under the rules above, in one transaction, and report what it did."""
    _check_run_spec(run)
    answers = list(answers)
    _check_one_answer_per_subject(answers)
    plans = [_plan(conn, run, answer) for answer in answers]
    added = sum(1 for p in plans if p.action == "add")
    overwritten = sum(1 for p in plans if p.action == "overwrite")
    kept = sum(1 for p in plans if p.action == "keep")
    skipped = sum(1 for p in plans if p.action == "skip")

    with conn:
        if added + overwritten + kept == 0:
            if run.status == "done":
                _touch_last_checked(conn, run)
                return RunOutcome(None, 0, 0, 0, skipped)
            run_id = _insert_run(conn, run, 0, 0, 0)
            return RunOutcome(run_id, 0, 0, 0, skipped)
        run_id = _insert_run(conn, run, added, overwritten, kept)
        for plan in plans:
            if plan.action == "skip":
                continue
            if plan.action == "keep":
                _keep_prior(conn, plan, run_id)
            _write(conn, run, run_id, plan)
    return RunOutcome(run_id, added, overwritten, kept, skipped)


def _check_run_spec(run: RunSpec) -> None:
    if run.origin not in ("study_import", "recomputed", "app"):
        raise ValueError(f"unknown run origin {run.origin!r}")
    if run.status not in ("done", "partial", "cant_run", "failed"):
        raise ValueError(f"unknown run status {run.status!r}")


def _check_one_answer_per_subject(answers: list[Answer]) -> None:
    """One current answer per subject is the store's whole shape, so a run may not bring two.

    Where two study files answer the same subject, one is chosen as current before the save
    routine is reached; a run holding both is a bug in the caller, not a merge to perform here.
    """
    seen: set[str] = set()
    for answer in answers:
        if answer.subject in seen:
            raise ValueError(
                f"this run holds two answers for {answer.subject!r}; one subject has one answer"
            )
        seen.add(answer.subject)
        names: set[str] = set()
        for measure in answer.measures:
            if measure.name in names:
                raise ValueError(
                    f"{answer.subject!r} reports {measure.name!r} twice"
                )
            names.add(measure.name)


def _plan(conn: sqlite3.Connection, run: RunSpec, answer: Answer) -> _Plan:
    """Decide, read-only, what this answer does to the store (rules 2-5)."""
    if answer.company_id != run.company_id or answer.check_id != run.check_id:
        raise ValueError(
            f"answer {answer.check_id} for company {answer.company_id} does not belong to this run"
        )
    if answer.status not in STATUSES:
        raise ValueError(f"unknown status {answer.status!r} on {answer.subject}")
    for measure in answer.measures:
        if measure.status not in STATUSES:
            raise ValueError(f"unknown status {measure.status!r} on measure {measure.name}")
    digest = inputs_digest(conn, run.check_id, answer.subject, answer.inputs, run.params)
    existing = conn.execute(
        "SELECT * FROM result WHERE company_id = ? AND check_id = ? AND subject = ?",
        (run.company_id, run.check_id, answer.subject),
    ).fetchone()
    if existing is None:
        return _Plan(answer, digest, None, "add")
    if existing["version"] == run.version and existing["inputs_digest"] == digest:
        return _Plan(answer, digest, existing, "skip")
    if run.origin == "study_import" and _written_by(conn, existing) != "study_import":
        return _Plan(answer, digest, existing, "skip")
    why, cause = _why_kept(conn, run, answer, existing)
    if why is None:
        return _Plan(answer, digest, existing, "overwrite")
    return _Plan(answer, digest, existing, "keep", why, cause)


def _written_by(conn: sqlite3.Connection, existing: sqlite3.Row) -> str:
    """The origin of the run that last wrote an answer: an import never replaces a recompute's."""
    return conn.execute(
        "SELECT origin FROM check_run WHERE run_id = ?", (existing["run_id"],)
    ).fetchone()["origin"]


def _why_kept(
    conn: sqlite3.Connection, run: RunSpec, answer: Answer, existing: sqlite3.Row
) -> tuple[str | None, str | None]:
    """Rule 5: the three changes that keep the prior answer, in the order the design names them.

    Anything else — a window that has now passed, a value that was not yet measurable — is rule 4
    and overwrites, because what it replaced was "not yet", not a different answer.
    """
    if existing["version"] != run.version:
        return "check_version", f"version {run.version}"
    old_inputs = {
        (row["kind"], row["ref"])
        for row in conn.execute(
            "SELECT kind, ref FROM result_input WHERE result_id = ?", (existing["result_id"],)
        )
    }
    new_inputs = set(answer.inputs)
    arrived = sorted(new_inputs - old_inputs)

    # A restatement: a filing this answer now reads covers the same company, period and basis as
    # one the prior answer read. Raw filings are append-only, so the revision sits beside the
    # original rather than replacing it, and the two filing ids differ.
    old_filings = sorted(ref for kind, ref in old_inputs if kind == "filing")
    if old_filings:
        placeholders = ",".join("?" * len(old_filings))
        for kind, filing_id in arrived:
            if kind != "filing":
                continue
            restated = conn.execute(
                "SELECT 1 FROM filing new JOIN filing old"
                "  ON old.company_id = new.company_id AND old.kind = new.kind"
                " AND old.period_end = new.period_end"
                " AND ifnull(old.basis, '') = ifnull(new.basis, '')"
                f" WHERE new.filing_id = ? AND old.filing_id IN ({placeholders})"
                "   AND old.filing_id <> new.filing_id",
                (filing_id, *old_filings),
            ).fetchone()
            if restated is not None:
                return "restatement", f"filing {filing_id}"

    # A corporate-action adjustment: a price series this answer now reads supersedes one the prior
    # answer read. Upstox re-adjusts its history on a split, so a pull is never topped up across
    # one; it is replaced by a full re-pull, and that re-pull is a new series.
    for kind, series_id in arrived:
        if kind != "series":
            continue
        superseded = conn.execute(
            "SELECT series_id FROM price_series WHERE superseded_by = ?", (series_id,)
        ).fetchall()
        if any(("series", row["series_id"]) in old_inputs for row in superseded):
            return "ca_adjustment", f"series {series_id}"
    return None, None


def _touch_last_checked(conn: sqlite3.Connection, run: RunSpec) -> None:
    """Rule 6: a `done` run that found nothing new only moves the latest run's `last_checked_at`."""
    conn.execute(
        "UPDATE check_run SET last_checked_at = ? "
        "WHERE run_id = (SELECT max(run_id) FROM check_run WHERE company_id = ? AND check_id = ?)"
        "  AND last_checked_at < ?",
        (run.started_at, run.company_id, run.check_id, run.started_at),
    )


def _insert_run(
    conn: sqlite3.Connection, run: RunSpec, added: int, overwritten: int, kept: int
) -> int:
    cur = conn.execute(
        "INSERT INTO check_run (company_id, check_id, version, origin, study_id, status, reason,"
        " data_as_of, started_at, finished_at, last_checked_at, n_added, n_overwritten, n_kept)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            run.company_id,
            run.check_id,
            run.version,
            run.origin,
            run.study_id,
            run.status,
            run.reason,
            run.data_as_of,
            run.started_at,
            run.finished_at or run.started_at,
            run.finished_at or run.started_at,
            added,
            overwritten,
            kept,
        ),
    )
    return int(cur.lastrowid)


def _keep_prior(conn: sqlite3.Connection, plan: _Plan, replaced_by_run: int) -> None:
    """Rule 5: copy the answer as it stood, measures, lineage and corrections, into the trail."""
    existing = plan.existing
    assert existing is not None
    measures = {
        row["name"]: [row["value"], row["text"], row["status"], row["reason"]]
        for row in conn.execute(
            "SELECT name, value, text, status, reason FROM measure WHERE result_id = ? ORDER BY name",
            (existing["result_id"],),
        )
    }
    inputs = [
        [row["kind"], row["ref"]]
        for row in conn.execute(
            "SELECT kind, ref FROM result_input WHERE result_id = ? ORDER BY kind, ref",
            (existing["result_id"],),
        )
    ]
    corrections = [
        dict(row)
        for row in conn.execute(
            "SELECT name, action, as_imported, corrected, rule, why, evidence, source_ref"
            "  FROM import_correction WHERE result_id = ? ORDER BY name, correction_id",
            (existing["result_id"],),
        )
    ]
    conn.execute(
        "INSERT INTO result_superseded (result_id, why, cause_ref, run_id, replaced_by_run,"
        " version, inputs_digest, code, text, status, reason, measures, inputs, corrections,"
        " computed_at, replaced_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            existing["result_id"],
            plan.why,
            plan.cause_ref,
            existing["run_id"],
            replaced_by_run,
            existing["version"],
            existing["inputs_digest"],
            existing["code"],
            existing["text"],
            existing["status"],
            existing["reason"],
            json.dumps(measures, sort_keys=True, separators=(",", ":")),
            json.dumps(inputs, separators=(",", ":")),
            json.dumps(corrections, sort_keys=True, separators=(",", ":")),
            existing["computed_at"],
            conn.execute("SELECT started_at FROM check_run WHERE run_id = ?", (replaced_by_run,))
            .fetchone()["started_at"],
        ),
    )


def _write(conn: sqlite3.Connection, run: RunSpec, run_id: int, plan: _Plan) -> None:
    answer = plan.answer
    computed_at = answer.computed_at or run.started_at
    if plan.existing is None:
        cur = conn.execute(
            "INSERT INTO result (company_id, check_id, subject, subject_date, version,"
            " inputs_digest, run_id, code, text, status, reason, computed_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                answer.company_id,
                answer.check_id,
                answer.subject,
                answer.subject_date,
                run.version,
                plan.digest,
                run_id,
                answer.code,
                answer.text,
                answer.status,
                answer.reason,
                computed_at,
            ),
        )
        result_id = int(cur.lastrowid)
    else:
        result_id = int(plan.existing["result_id"])
        conn.execute(
            "UPDATE result SET subject_date = ?, version = ?, inputs_digest = ?, run_id = ?,"
            " code = ?, text = ?, status = ?, reason = ?, computed_at = ? WHERE result_id = ?",
            (
                answer.subject_date,
                run.version,
                plan.digest,
                run_id,
                answer.code,
                answer.text,
                answer.status,
                answer.reason,
                computed_at,
                result_id,
            ),
        )
        conn.execute("DELETE FROM measure WHERE result_id = ?", (result_id,))
        conn.execute("DELETE FROM result_input WHERE result_id = ?", (result_id,))
        conn.execute("DELETE FROM import_correction WHERE result_id = ?", (result_id,))
    conn.executemany(
        "INSERT INTO measure (result_id, name, value, text, status, reason) VALUES (?,?,?,?,?,?)",
        [
            (result_id, m.name, m.value, m.text, m.status, m.reason)
            for m in answer.measures
        ],
    )
    conn.executemany(
        "INSERT INTO result_input (result_id, kind, ref) VALUES (?,?,?)",
        [(result_id, kind, ref) for kind, ref in sorted(set(answer.inputs))],
    )
    conn.executemany(
        "INSERT INTO import_correction (result_id, name, action, as_imported, corrected, rule,"
        " why, evidence, source_ref) VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (
                result_id,
                c.name,
                c.action,
                c.as_imported,
                c.corrected,
                c.rule,
                c.why,
                c.evidence,
                c.source_ref,
            )
            for c in answer.corrections
        ],
    )
