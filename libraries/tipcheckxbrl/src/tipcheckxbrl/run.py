"""Step 5 for one company: read its XBRL files from the data folder and save the answers.

Labelling, as the design fixes it (`docs/store.md` rule 8): each check is one `check_run` with
`origin = recomputed`, `study_id = recompute:v3v4`, version `VERSIONS[check]`. A recomputed answer
replaces the study's answer for the same subject as a check-version change, so the study's answer
moves into the trail. A subject the recompute cannot answer is **not written** — the study's answer
stays current — and the run is `partial` with the reason. A run that would write nothing writes no
row at all (`save.py` rule 6); the report still says why.

What each check reads for a release (same company, same basis):

| Check | Filings |
|---|---|
| `results_quality` (the signs) | the release; the same quarter a year earlier; the filing six months earlier |
| `balance_sheet` | the latest March or September filing; the same half-year a year earlier |
| `valuation` | the four quarters to the release; the balance-sheet filing; the shareholding filing; the close |

Every filing consulted is an input of the answer, read or not, and so is the `source` row of each
file actually read (its sha256): fetching a file that was missing, or a restated one, changes the
answer's inputs digest and so the answer.

How long a period a filing covers is the store's to say (`docs/store.md`,
`period_length_from_filing/1`), not the file's dates alone: `filing.period_months` is handed to the
reader. A filing the store holds back is not read at all: it is a `held_back` gap wherever it is
needed. One the store has no figures for has no length either, and there the file's dates decide.
Where the settled length changed how a filing is read, the settled list's own `source` row is an
input too, so settling a filing later changes the answers that read it.

A release that cannot be answered because of a held-back filing is written only where a recompute's
own answer is current, with the reason and no figures, as step 1 does (`tipcheckrecompute.run`).

`results_quality` holds step 1's headline (direction, change, size ...) and step 5's signs in one
answer, because the store keeps one current answer per subject. The signs depend on step 1's
direction, so this run writes `results_quality` only when it is handed step 1 (`Step1`); without
it the signs are computed for nobody and the check is reported as waiting on step 1.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping, Protocol, Sequence

from tipcheckrecompute.answers import VERSION as STEP1_VERSION
from tipcheckrecompute.direction import NOT_SETTLED
from tipcheckrecompute.run import recompute_answered
from tipcheckstore.save import Answer, Measure, RunOutcome, RunSpec, save_run

from . import method
from .instance import Instance, NotAnInstance, read_instance
from .method import Doc, Gap, Release
from .prices import NoPrices, Prices
from .shares import NoCount, share_count

VERSION = "recompute-v3v4/2"
"""Version 1 went by the file's dates alone for the period a filing covers."""
BALANCE_SHEET_VERSION = "recompute-v3v4/3"
"""Version 2 took capex off operating cash flow with the sign it was filed with, so a capex filed
negative raised free cash flow instead of lowering it."""
STUDY_ID = "recompute:v3v4"
ORIGIN = "recomputed"
CHECKS = ("results_quality", "balance_sheet", "valuation")
VERSIONS = {"results_quality": STEP1_VERSION, "balance_sheet": BALANCE_SHEET_VERSION, "valuation": VERSION}
"""A `results_quality` answer holds step 1 and step 5 together, so it has one version: step 1's."""


@dataclass(frozen=True)
class Label:
    """Whose answers a run writes: the recompute's by default. The app runs the same method for
    the company the user picks, and labels what it writes as its own (`origin = app`, its own
    check versions), so its answers replace the recompute's or the study's as a version change."""

    origin: str = ORIGIN
    study_id: str | None = STUDY_ID
    versions: Mapping[str, str] = field(default_factory=lambda: dict(VERSIONS))


RECOMPUTE = Label()
SOURCE_KIND = "nse_results_xbrl"
SETTLED_LIST = "tipcheckseed/period_lengths.csv"  # its `source` row: the filings whose length was settled
IST = timezone(timedelta(hours=5, minutes=30))

TITLES = {
    "results_quality": ("How good the latest quarter really is", 1),
    "valuation": ("What it costs against what it earns", 6),
    "balance_sheet": ("Borrowings, cash and receivables", 7),
}

NEW_MEASURES = (
    # name, label, unit, check_id, description
    ("finance_cost_share", "Finance cost as a share of revenue", "pct", "results_quality",
     "The quarter's finance costs over its revenue"),
    ("borrowings_to_revenue", "Borrowings against a year's revenue", "pct", "results_quality",
     "Borrowings over four times the quarter's revenue"),
    ("credit_cost_change", "Credit cost change", "pp", "results_quality",
     "An NBFC's impairment on financial instruments as a share of revenue, year on year"),
    ("book_value", "Equity of the owners", "INR", "valuation",
     "From the latest March or September balance sheet"),
    ("net_debt", "Borrowings less cash", "INR", "valuation",
     "Borrowings less cash, bank balances and current investments"),
    ("ebitda_ttm", "Operating profit before depreciation, trailing twelve months", "INR", "valuation",
     "Profit before exceptional items and tax, plus finance costs and depreciation, less other income"),
)


QUIET_START, QUIET_END = time(8, 0), time(16, 30)


def in_quiet_hours(now: datetime) -> bool:
    """08:00-16:30 IST on a weekday: no heavy job runs on this host then."""
    t = now.astimezone(IST)
    return t.weekday() < 5 and QUIET_START <= t.time() < QUIET_END


def now_ist() -> str:
    return datetime.now(IST).replace(microsecond=0).isoformat()


def months_before(period_end: str, months: int) -> str:
    """The month end `months` before `period_end` (both ISO dates)."""
    d = date.fromisoformat(period_end)
    month, year = d.month - months, d.year
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def balance_sheet_period(period_end: str) -> str:
    """The latest March or September period end on or before `period_end`."""
    return period_end if int(period_end[5:7]) in (3, 9) else months_before(period_end, 3)


# --- step 1, as this step receives it ----------------------------------------


@dataclass(frozen=True)
class Step1Part:
    """Step 1's answer for one release: its headline and the measures that say it."""

    direction: str | None  # up | down | flat | None (not judged)
    measures: Sequence[Measure] = ()
    inputs: Sequence[tuple[str, int]] = ()
    code: str | None = None
    status: str = "ok"
    reason: str | None = None


class Step1(Protocol):
    """Step 1 (the results direction), handed to this run so one answer holds both steps."""

    params: dict

    def part(self, conn: sqlite3.Connection, company_id: int, period_end: str, basis: str) -> Step1Part | None:
        """Step 1's part for the release, or None when step 1 cannot answer it."""


STEP5_QUALITY = frozenset({
    "margin", "margin_change", "other_income_share", "exceptional_share", "tax_change",
    "core_profit_yoy", "finance_cost_yoy", "finance_cost_share", "borrowings_6m",
    "borrowings_to_revenue", "credit_cost_change", "audit", "signs_against", "signs_list",
})
"""The `results_quality` measures step 5 writes; everything else in the answer is step 1's."""


class StoredStep1:
    """Step 1 as a step-1 run already saved it: the current `results_quality` answer of its
    version, less step 5's own measures (a second step-5 run reads its own merged answer back).

    The step-1 run writes first; this run then overwrites the answer in place with both steps
    (`save.py` rule 4: same version, the inputs changed). A later step-1 run on its own would
    overwrite it back without the signs, so step 1 is run before step 5 whenever it is re-run.
    """

    params = {"step1": f"the results_quality answer step 1 saved, version {STEP1_VERSION}"}

    def part(self, conn: sqlite3.Connection, company_id: int, period_end: str, basis: str) -> Step1Part | None:
        row = conn.execute(
            "SELECT r.result_id, r.code, r.status, r.reason FROM result r JOIN check_run c USING (run_id)"
            " WHERE r.company_id = ? AND r.check_id = 'results_quality' AND r.subject = ?"
            "   AND r.version = ? AND c.origin = ?",
            (company_id, f"release/{period_end}/{basis}", STEP1_VERSION, ORIGIN),
        ).fetchone()
        if row is None:
            return None
        measures = tuple(
            Measure(m["name"], m["value"], m["text"], m["status"], m["reason"])
            for m in conn.execute(
                "SELECT name, value, text, status, reason FROM measure WHERE result_id = ? ORDER BY name",
                (row["result_id"],),
            )
            if m["name"] not in STEP5_QUALITY
        )
        direction = next((m.text for m in measures if m.name == "direction" and m.status == "ok"), None)
        inputs = [(r["kind"], r["ref"]) for r in conn.execute(
            "SELECT kind, ref FROM result_input WHERE result_id = ?", (row["result_id"],))]
        return Step1Part(direction if direction in ("up", "down", "flat") else None, measures, inputs,
                         code=row["code"], status=row["status"], reason=row["reason"])


# --- the filings, and reading them -------------------------------------------


@dataclass(frozen=True)
class Filing:
    filing_id: int
    period_end: str
    basis: str
    fmt: str
    broadcast_at: str | None
    locator: str
    outcome: str
    detail: str | None
    months: int | None  # how long a period its figures cover, as the store settled it
    held_back: bool  # its figures are on file and held back: what they cover is not settled


@dataclass
class Read:
    """A filing as read: the instance or the gap, and the source rows that decided it: the bytes
    read, and the settled list where the file's dates alone would have been read differently."""

    doc: Instance | Gap
    source_id: int | None = None
    settled_by: int | None = None


@dataclass
class Report:
    """What one company's run did, check by check, and what it could not answer."""

    company_id: int
    outcomes: dict[str, RunOutcome | None] = field(default_factory=dict)
    answered: dict[str, int] = field(default_factory=dict)
    not_answered: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    waiting: dict[str, str] = field(default_factory=dict)
    held_back_at_import: list[str] = field(default_factory=list)
    disagreements: list[tuple[str, str]] = field(default_factory=list)
    """Releases whose file contradicts the store's settled length: read by the file, and listed."""


class Company:
    """One company's results filings and the files behind them."""

    def __init__(self, conn: sqlite3.Connection, company_id: int, data_dir: Path, now: Callable[[], str]):
        self.conn, self.company_id, self.data_dir, self.now = conn, company_id, data_dir, now
        rows = conn.execute(
            "SELECT f.filing_id, f.period_end, f.basis, f.xbrl_format, f.broadcast_at,"
            "       s.locator, s.outcome, s.detail, f.period_months,"
            "       f.period_months IS NULL AND EXISTS (SELECT 1 FROM filing_fact x"
            "         WHERE x.filing_id = f.filing_id AND x.status = 'held_back') AS held_back"
            "  FROM filing f JOIN source s USING (source_id)"
            " WHERE f.company_id = ? AND f.kind = 'results' AND f.basis IS NOT NULL"
            " ORDER BY f.period_end, f.basis, f.filing_id",
            (company_id,),
        ).fetchall()
        # A revision sits beside the original (raw layers are append-only); the newest is read.
        self.filings: dict[tuple[str, str], Filing] = {}
        for r in rows:
            self.filings[(r["period_end"], r["basis"])] = Filing(
                r["filing_id"], r["period_end"], r["basis"], r["xbrl_format"] or "indas",
                r["broadcast_at"], r["locator"], r["outcome"], r["detail"],
                r["period_months"], bool(r["held_back"]),
            )
        settled = conn.execute(
            "SELECT max(source_id) AS source_id FROM source WHERE locator = ?", (SETTLED_LIST,)).fetchone()
        self._settled_list: int | None = settled["source_id"]
        self._reads: dict[int, Read] = {}

    def releases(self) -> list[Filing]:
        return [self.filings[k] for k in sorted(self.filings)]

    def at(self, period_end: str, basis: str) -> Filing | None:
        return self.filings.get((period_end, basis))

    def read(self, filing: Filing | None) -> Read | None:
        if filing is None:
            return None
        if filing.filing_id not in self._reads:
            self._reads[filing.filing_id] = self._read(filing)
        return self._reads[filing.filing_id]

    def _read(self, filing: Filing) -> Read:
        if filing.outcome != "content":
            why = filing.detail or "no file"
            return Read(Gap("not_in_filing" if filing.outcome == "absent" else "held_back", why))
        if filing.held_back:
            return Read(Gap("held_back", NOT_SETTLED), settled_by=self._settled_list)
        path = self.data_dir / filing.locator
        if not path.is_file():
            failed = self.conn.execute(
                "SELECT outcome, detail FROM source WHERE kind = ? AND locator = ?"
                "   AND outcome IN ('absent', 'failed', 'refused')"
                " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
                (SOURCE_KIND, filing.locator),
            ).fetchone()
            if failed is not None and failed["outcome"] == "absent":
                return Read(Gap("not_in_filing", failed["detail"]))
            if failed is not None:
                return Read(Gap("unavailable", f"the fetch {failed['outcome']}: {failed['detail']}"))
            return Read(Gap("unavailable", "the XBRL file has not been fetched yet"))
        blob = path.read_bytes()
        source_id = self._source_for(filing, hashlib.sha256(blob).hexdigest())
        try:
            doc = read_instance(path, filing.period_end, filing.months)
            decided = filing.months in (6, 12) or doc.quarter_context == "settled"
            return Read(doc, source_id, self._settled_list if decided else None)
        except NotAnInstance as exc:
            return Read(Gap("unavailable", f"the file on disk is not an XBRL instance ({exc})"), source_id)

    def _source_for(self, filing: Filing, sha256: str) -> int:
        """The `source` row of these bytes: the fetch's own, else one recorded now."""
        row = self.conn.execute(
            "SELECT source_id FROM source WHERE kind = ? AND locator = ? AND sha256 = ?"
            " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
            (SOURCE_KIND, filing.locator, sha256),
        ).fetchone()
        if row is not None:
            return int(row["source_id"])
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO source (kind, locator, sha256, published_at, fetched_at, outcome, detail)"
                " SELECT kind, locator, ?, published_at, ?, 'content', ? FROM source"
                "  WHERE source_id = (SELECT source_id FROM filing WHERE filing_id = ?)",
                (sha256, self.now(), "found in the data folder; not fetched by `tipcheck-xbrl fetch`",
                 filing.filing_id),
            )
        return int(cur.lastrowid)

    def doc(self, filing: Filing | None) -> Doc:
        read = self.read(filing)
        return None if read is None else read.doc

    def inputs(self, filings: Sequence[Filing | None]) -> list[tuple[str, int]]:
        out: set[tuple[str, int]] = set()
        for filing in filings:
            if filing is None:
                continue
            out.add(("filing", filing.filing_id))
            read = self.read(filing)
            for source_id in (read.source_id, read.settled_by) if read is not None else ():
                if source_id is not None:
                    out.add(("source", source_id))
        return sorted(out)

    def release(self, filing: Filing) -> tuple[Release, list[Filing | None], list[Filing | None], list[Filing | None]]:
        """The release as the method takes it, and the filings each check consulted."""
        pe, basis = filing.period_end, filing.basis
        year = self.at(months_before(pe, 12), basis)
        six = self.at(months_before(pe, 6), basis)
        bs_period = balance_sheet_period(pe)
        bs = self.at(bs_period, basis)
        bs_year = self.at(months_before(bs_period, 12), basis)
        trailing = [filing] + [self.at(months_before(pe, 3 * k), basis) for k in (1, 2, 3)]
        this = self.doc(filing)
        assert isinstance(this, Instance)
        release = Release(
            period_end=pe, basis=basis, fmt=filing.fmt, this=this,
            year_ago=self.doc(year), six_months_ago=self.doc(six),
            balance_sheet=self.doc(bs), balance_sheet_period=bs_period,
            balance_sheet_year_ago=self.doc(bs_year),
            trailing=[self.doc(f) for f in trailing],
        )
        return release, [filing, year, six], [bs, bs_year], trailing + [bs]


# --- the run ------------------------------------------------------------------


def ensure_definitions(
    conn: sqlite3.Connection, params: str, checks: Sequence[str] = CHECKS, label: Label = RECOMPUTE
) -> None:
    """The check versions and measure names this run writes under (definitions, not answers)."""
    with conn:
        for check_id in checks:
            existing = conn.execute(
                "SELECT title, card_order FROM check_def WHERE check_id = ? ORDER BY version LIMIT 1",
                (check_id,),
            ).fetchone()
            title, order = (existing["title"], existing["card_order"]) if existing else TITLES[check_id]
            conn.execute(
                "INSERT OR IGNORE INTO check_def (check_id, version, title, card_order, params, code_sha)"
                " VALUES (?,?,?,?,?,?)",
                (check_id, label.versions[check_id], title, order, params, code_sha()),
            )
        conn.executemany(
            "INSERT OR IGNORE INTO measure_def (name, label, unit, check_id, description) VALUES (?,?,?,?,?)",
            NEW_MEASURES,
        )


def code_sha() -> str:
    """The method's own fingerprint: the three modules whose change would change an answer."""
    digest = hashlib.sha256()
    here = Path(__file__).parent
    for name in ("instance.py", "method.py", "shares.py"):
        digest.update((here / name).read_bytes())
    return digest.hexdigest()


def run_params(step1: Step1 | None = None) -> str:
    params: dict = {"step": 5, **method.PARAMS, "share_count_rule": "share_count_from_shp/1",
                    "period_length_rule": "period_length_from_filing/1"}
    if step1 is not None:
        params["step1"] = step1.params
    return json.dumps(params, sort_keys=True, separators=(",", ":"))


def recompute_company(
    conn: sqlite3.Connection,
    company_id: int,
    data_dir: str | Path,
    *,
    prices: Prices | None = None,
    step1: Step1 | None = None,
    now: Callable[[], str] = now_ist,
    checks: Sequence[str] = CHECKS,
    label: Label = RECOMPUTE,
    since: str | None = None,
) -> Report:
    """Run step 5 for one company and save what it can answer.

    `checks` are the ones written (each still one `check_run`), `label` says whose answers they are,
    and `since` leaves the releases that ended before it unanswered and unlisted: the earlier
    filings are still read where a later release compares itself with them. (A valuation's P/E
    against its own history would start at `since` too; the app passes it for results quality.)"""
    prices = prices or NoPrices()
    company = Company(conn, company_id, Path(data_dir), now)
    params = run_params()
    ensure_definitions(conn, params, checks, label)
    report = Report(company_id)
    started = now()
    answers: dict[str, list[Answer]] = {c: [] for c in CHECKS}
    skipped: dict[str, list[tuple[str, str]]] = {c: [] for c in CHECKS}
    withdrawn: dict[str, list[Answer]] = {c: [] for c in CHECKS}
    history: dict[str, list[float]] = {}
    history_inputs: dict[str, set[tuple[str, int]]] = {}

    def withdraw(check: str, filing: Filing, gap: Doc, why: str, reads: Sequence[Filing | None]) -> None:
        """Replace an earlier recompute's answer that rests on a held-back filing by the reason."""
        subject = f"release/{filing.period_end}/{filing.basis}"
        if isinstance(gap, Gap) and gap.status == "held_back" and recompute_answered(conn, company_id, subject, check):
            withdrawn[check].append(Answer(
                company_id, check, subject, filing.period_end,
                status=gap.status, reason=why, inputs=company.inputs(reads),
            ))

    for filing in company.releases():
        if since is not None and filing.period_end < since:
            continue
        subject = f"release/{filing.period_end}/{filing.basis}"
        this = company.doc(filing)
        if not isinstance(this, Instance):
            why = this.reason if isinstance(this, Gap) else "no file"
            for check in CHECKS:
                skipped[check].append((subject, why))
            for check in ("balance_sheet", "valuation"):  # results_quality is step 1's to withdraw
                withdraw(check, filing, this, why, [filing])
            continue
        if this.disagreement:
            report.disagreements.append((subject, this.disagreement))
        release, quality_reads, balance_reads, value_reads = company.release(filing)

        if step1 is not None:
            part1 = step1.part(conn, company_id, filing.period_end, filing.basis)
            gap = _unfetched(_quality_reads(release))
            if part1 is None:
                skipped["results_quality"].append((subject, "step 1 did not answer this release"))
            elif gap is not None:
                skipped["results_quality"].append((subject, f"an earlier filing is {gap.status}: {gap.reason}"))
            else:
                part5 = method.quality(release, part1.direction)
                answers["results_quality"].append(Answer(
                    company_id, "results_quality", subject, filing.period_end,
                    code=part1.code, status=part1.status, reason=part1.reason,
                    measures=_merge(part1.measures, part5.measures),
                    inputs=sorted(set(part1.inputs) | set(company.inputs(quality_reads))),
                ))

        if isinstance(release.balance_sheet, Gap) and release.fmt not in method.NOT_READ:
            gap = release.balance_sheet
            why = f"the balance-sheet filing is {gap.status}: {gap.reason}"
            skipped["balance_sheet"].append((subject, why))
            withdraw("balance_sheet", filing, gap, why, balance_reads)
        else:
            part = method.balance_sheet(release)
            answers["balance_sheet"].append(Answer(
                company_id, "balance_sheet", subject, filing.period_end,
                measures=part.measures, inputs=company.inputs(balance_reads),
            ))

        released = (filing.broadcast_at or "")[:10]
        price = prices.close_before(company_id, released) if released else None
        count = share_count(conn, company_id, price.session_date, price.adjusted_to) if price else None
        gap = _unfetched(_value_reads(release))
        if gap is not None:
            skipped["valuation"].append((subject, f"a filing it reads is {gap.status}: {gap.reason}"))
        elif not released:
            skipped["valuation"].append((subject, "no release time on file, so no close before it"))
        elif price is None:
            skipped["valuation"].append((subject, getattr(prices, "reason", "no close before the release")))
        elif isinstance(count, NoCount):
            skipped["valuation"].append((subject, count.reason))
        else:
            part = method.valuation(release, price, count)
            pe = (part.figures or {}).get("pe")
            inputs = set(company.inputs(value_reads))
            if count.filing_id is not None:
                inputs.add(("filing", count.filing_id))
            if price.series_id is not None:
                inputs.add(("series", price.series_id))
            earlier = history.setdefault(filing.basis, [])
            earlier_inputs = history_inputs.setdefault(filing.basis, set())
            answers["valuation"].append(Answer(
                company_id, "valuation", subject, filing.period_end,
                measures=(*part.measures, method.against_own_history(pe, earlier)),
                # P/E against its own history reads the same basis's earlier P/Es, so their inputs too.
                inputs=sorted(inputs | earlier_inputs),
            ))
            if pe is not None:
                earlier.append(pe)
                earlier_inputs |= inputs

    for check in checks:
        if check == "results_quality" and step1 is None:
            report.waiting[check] = "the signs need step 1's direction; nothing written without it"
            continue
        report.answered[check] = len(answers[check])
        report.not_answered[check] = skipped[check]
        status, reason = _status(len(answers[check]), skipped[check])
        report.outcomes[check] = save_run(
            conn,
            RunSpec(
                company_id=company_id, check_id=check, version=label.versions[check], origin=label.origin,
                started_at=started, study_id=label.study_id, status=status, reason=reason,
                data_as_of=max((f.period_end for f in company.releases()), default=None),
                finished_at=now(),
                params=run_params(step1) if check == "results_quality" else params,
            ),
            answers[check] + withdrawn[check],
        )
    report.held_back_at_import = _held_back_at_import(conn, company_id)
    return report


def _quality_reads(release: Release) -> list[Doc]:
    """The earlier filings the signs read for this format."""
    if release.fmt == "insurer":
        return []
    if release.fmt in method.LENDERS or not release.this.has_balance_sheet:
        return [release.year_ago]
    return [release.year_ago, release.six_months_ago]


def _value_reads(release: Release) -> list[Doc]:
    """The filings valuation reads for this format."""
    docs = [] if release.fmt == "insurer" else list(release.trailing)
    if release.fmt not in ("banking", "insurer"):
        docs.append(release.balance_sheet)
    return docs


def _unfetched(docs: Sequence[Doc]) -> Gap | None:
    """The first filing not on disk yet, or unreadable: a gap a later fetch can clear."""
    return next((d for d in docs if isinstance(d, Gap) and d.status == "unavailable"), None)


def _merge(first: Sequence[Measure], second: Sequence[Measure]) -> tuple[Measure, ...]:
    """Step 1's measures, then step 5's; step 5 does not report a name step 1 already does."""
    names = {m.name for m in first}
    return (*first, *(m for m in second if m.name not in names))


_URL_AT_END = re.compile(r": https?://\S+$")


def why_counts(skipped: Sequence[tuple[str, str]]) -> str:
    """Each reason with how many releases it kept out, most first. A failed fetch's reason ends with
    the file's URL, which its `source` row keeps; it is left out here so one cause is counted once."""
    counts: dict[str, int] = {}
    for _, why in skipped:
        why = _URL_AT_END.sub("", why)
        counts[why] = counts.get(why, 0) + 1
    return "; ".join(f"{n} {why}" for why, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _status(answered: int, skipped: list[tuple[str, str]]) -> tuple[str, str | None]:
    if not skipped:
        return "done", None
    words = why_counts(skipped)
    return ("partial" if answered else "cant_run"), f"{len(skipped)} of {answered + len(skipped)} releases not answered: {words}"


def _held_back_at_import(conn: sqlite3.Connection, company_id: int) -> list[str]:
    """The releases the seed held back (one file listed for two periods): listed, not guessed."""
    symbols = [r["value"] for r in conn.execute(
        "SELECT value FROM company_alias WHERE company_id = ? AND kind = 'nse_symbol'", (company_id,))]
    out: list[str] = []
    for symbol in symbols:
        out += [r["locator"] for r in conn.execute(
            "SELECT locator FROM source WHERE kind = ? AND outcome = 'refused' AND locator LIKE ?"
            " ORDER BY locator",
            (SOURCE_KIND, f"(file listed for two periods) {symbol} %"),
        )]
    return out
