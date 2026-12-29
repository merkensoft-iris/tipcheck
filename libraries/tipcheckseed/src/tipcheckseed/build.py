"""Building the seed pack: everything the studies already found, in one pass over their files.

Nothing here fetches. Every number comes out of a file whose path, size and sha256 go into the
pack's `MANIFEST.json`, so the pack says exactly what it was built from. The build is
deterministic — files in a fixed order, rows in file order, keys assigned as they are first seen —
so running it twice over the same inputs gives a byte-identical `SHA256SUMS`.

Where two study files answer the same subject, one is current and the other is checked against it,
never both: the 15 companies' own rows stand over `events.csv` for the releases they share, and
the 907 scan's outcome carries the breakout numbers beside it. The agreement is counted and
recorded in the manifest rather than stored twice.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from tipcheckstore.pack import SeedPack, sha256_file

from . import evidence as evidence_mod
from . import measures, normalise as nz, periods
from .correct import ShareCounts
from .factors import HAND_CODED, ISIN_CHANGES, RULE
from .identity import CompanyRegister, alias_rows
from .inputs import DUPLICATE_EVENT_COPIES, INPUTS, Inputs

SEED_VERSION = "2026-12-v2"
IMPORTED_AT = "2026-12-14T00:00:00+05:30"
"""The instant the seed is stamped with. Fixed, not the wall clock: a pack built twice must be
byte-identical, and every answer in it was found before this date anyway."""

EVIDENCE_PACK = "dec-2026"
RAW_RESULTS = "raw/nse/results-xbrl/"
RAW_SHP = "raw/nse/shp-xbrl/"

CHECKS: dict[str, tuple[str, int | None, dict[str, Any]]] = {
    "results_quality": (
        "How good the latest quarter really is", 1,
        {"flat_band_pct": 5.0, "basis": "year on year where the same quarter exists, else the previous quarter"},
    ),
    "price_reaction": (
        "How the price took past results", 2,
        {"reaction_band_pct": 2.0, "benchmark": "NIFTYBEES", "read": "close of the reaction session against the last close before the release"},
    ),
    "shareholding": ("Who owns it, and what is pledged", 3, {}),
    "breakouts": (
        "Breakouts out of a base, and whether they held", 4,
        {"hold_sessions": 20, "rise_pct": 5.0},
    ),
    "vs_market": (
        "How it has done against the market", 5,
        {"windows": [5, 10, 21, 42, 63], "benchmark": "NIFTYBEES"},
    ),
    "valuation": ("What it costs against what it earns", 6, {"share_count_rule": RULE}),
    "balance_sheet": ("Borrowings, cash and receivables", 7, {}),
    "risks_news": ("Risks and news around the release", 8, {}),
    "breakout_gates": (
        "What each persona's gates said about a breakout", None,
        {"personas": ["minervini", "qullamaggie", "tori"]},
    ),
}


@dataclass
class _Run:
    key: str
    company_key: str
    check_id: str
    study_id: str
    data_as_of: str | None = None


class Builder:
    """One build of the seed pack."""

    def __init__(
        self, inputs: Inputs, *, version: str = SEED_VERSION, period_lengths: Path = periods.LIST
    ) -> None:
        self.inputs = inputs
        self.version = version
        self.pack = SeedPack(version=version)
        self.register = CompanyRegister()
        self._source_keys: dict[tuple[str, str], str] = {}
        self._filing_keys: dict[str, str] = {}
        self._runs: dict[tuple[str, str, str], _Run] = {}
        self._counts = {"source": 0, "filing": 0, "result": 0, "news": 0, "run": 0}
        self._share_counts = ShareCounts()
        self._notes: dict[str, Any] = {}
        self._file_sources: dict[str, str] = {}
        self._facts: set[tuple[str, str, str]] = set()
        self._check_versions: dict[tuple[str, str], str] = {}
        self._filing_by_release: dict[tuple[str, str, str], str] = {}
        self._breakout_subjects: set[tuple[str, str]] = set()
        self._rows15_subjects: set[tuple[str, str, str]] = set()
        self._period_list = period_lengths
        self._periods: dict[tuple[str, str], periods.PeriodLength] = {}
        self._period_stored: dict[tuple[str, str], dict[str, float]] = {}
        self._period_source = ""

    # --- small helpers ----------------------------------------------------

    def _key(self, kind: str) -> str:
        self._counts[kind] += 1
        return str(self._counts[kind])

    def _source(
        self, kind: str, locator: str, *, sha256: str | None = None, published_at: str | None = None,
        outcome: str = "content", detail: str | None = None,
    ) -> str:
        existing = self._source_keys.get((kind, locator))
        if existing is not None:
            return existing
        key = self._key("source")
        self._source_keys[(kind, locator)] = key
        self.pack.add("source", {
            "source_key": key, "kind": kind, "locator": locator, "sha256": sha256,
            "published_at": published_at, "fetched_at": IMPORTED_AT, "outcome": outcome,
            "detail": detail,
        })
        return key

    def _run_for(self, company_key: str, check_id: str, study_id: str) -> _Run:
        key = (company_key, check_id, study_id)
        run = self._runs.get(key)
        if run is None:
            run = _Run(self._key("run"), company_key, check_id, study_id)
            self._runs[key] = run
        return run

    def _answer(
        self, run: _Run, subject: str, subject_date: str | None, *, code: str | None = None,
        text: str | None = None, status: str = "ok", reason: str | None = None,
        measures_: Iterable[tuple] = (), inputs_: Iterable[tuple[str, str]] = (),
        corrections: Iterable[dict[str, Any]] = (), computed_at: str = IMPORTED_AT,
    ) -> str:
        key = self._key("result")
        if subject_date and (run.data_as_of is None or subject_date > run.data_as_of):
            run.data_as_of = subject_date
        if run.check_id == "breakouts" and subject.startswith("breakout/"):
            self._breakout_subjects.add((run.company_key, subject.removeprefix("breakout/")))
        self.pack.add("result", {
            "result_key": key, "run_key": run.key, "company_key": run.company_key,
            "check_id": run.check_id, "subject": subject, "subject_date": subject_date,
            "code": code, "text": text, "status": status, "reason": reason,
            "computed_at": computed_at,
        })
        for name, value, mtext, mstatus, mreason in measures_:
            if name not in measures.DEFS:
                raise KeyError(f"measure {name!r} has no definition in measures.py")
            self.pack.add("measure", {
                "result_key": key, "name": name, "value": value, "text": mtext,
                "status": mstatus, "reason": mreason,
            })
        for kind, ref_key in inputs_:
            self.pack.add("result_input", {"result_key": key, "kind": kind, "ref_key": ref_key})
        for correction in corrections:
            self.pack.add("import_correction", dict(correction, result_key=key))
        return key

    # --- the build --------------------------------------------------------

    def run(self) -> SeedPack:
        missing = self.inputs.require_all()
        if missing:
            raise FileNotFoundError("these study files are not where they should be:\n  " + "\n  ".join(missing))
        self._read_study_files()
        self._register_companies()
        self._write_companies()
        self._load_results_filings()
        self._load_shareholding_filings()
        self._load_corporate_actions()
        self._apply_period_lengths()
        self._write_check_defs()
        self._write_answers()
        self._record_period_lengths()
        self._write_runs()
        self._write_evidence()
        self._write_manifest()
        return self.pack

    # --- provenance -------------------------------------------------------

    def _read_study_files(self) -> None:
        """One `source` row per study file read, with its own sha256, before anything is parsed."""
        for spec in INPUTS:
            path = self.inputs.path(spec.name)
            if spec.name == "shp_dir":
                for symbol, file in self.inputs.shp_files():
                    self._file_sources[f"shp:{symbol}"] = self._source(
                        "study_file", f"{spec.path}/{file.name}", sha256=sha256_file(file),
                        detail=f"{spec.study_id}: {spec.what}",
                    )
                continue
            self._file_sources[spec.name] = self._source(
                "study_file", spec.path, sha256=sha256_file(path),
                detail=f"{spec.study_id}: {spec.what}",
            )
        self._check_duplicate_events()

    def _check_duplicate_events(self) -> None:
        """Four copies of `events.csv` survive; read one and prove the others say the same thing."""
        base = {(r["sym"], r["quarter"], r["basis"]): r for r in self.inputs.rows("events")}
        report = {}
        for name in DUPLICATE_EVENT_COPIES:
            rows = self.inputs.rows(name)
            other = {(r["sym"], r["quarter"], r["basis"]): r for r in rows}
            shared_columns = sorted(set(rows[0]) & set(next(iter(base.values()))))
            differing = sum(
                1
                for key, row in other.items()
                if key not in base or any(row[c] != base[key][c] for c in shared_columns)
            )
            report[name] = {
                "sha256": sha256_file(self.inputs.path(name)),
                "rows": len(rows),
                "columns": len(rows[0]),
                "shared_columns": len(shared_columns),
                "rows_differing_on_a_shared_column": differing,
                "verdict": "duplicate" if differing == 0 and len(rows) == len(base) else "DIFFERS",
            }
        self._notes["events_csv_copies"] = report

    # --- identity ---------------------------------------------------------

    def _register_companies(self) -> None:
        for row in self.inputs.json("rows4_15"):
            released = (row.get("released") or "")[:10] or None
            self.register.see_symbol(row["sym"], released)
            if row.get("sector"):
                self.register.see_sector(row["sym"], row.get("sector"), row.get("industry"))
        for symbol, file in self.inputs.shp_files():
            self.register.see_symbol(symbol)
            for entry in json.loads(file.read_text(encoding="utf-8")):
                self.register.see_symbol(symbol, entry.get("as_of"))
                other = entry.get("xbrl_symbol")
                if other and other != symbol:
                    self.register.see_rename(symbol, other, entry.get("as_of"))
        for row in self.inputs.rows("financials"):
            self.register.see_symbol(row["symbol"], nz.dmy_to_iso(row["period_end"]))
        for row in self.inputs.rows("events"):
            self.register.see_isin(row["sym"], row["isin"] or None, (row["released"] or "")[:10] or None)
            self.register.see_sector(row["sym"], nz.word(row.get("sector")), None)
        for row in self.inputs.rows("breakouts"):
            self.register.see_isin(row["symbol"], row["isin"] or None, row["breakout_date"])
        for row in self.inputs.rows("breakouts_long"):
            self.register.see_isin(row["symbol"], row["isin"] or None, row["breakout_date"])
        for row in self.inputs.rows("investigation"):
            self.register.see_symbol(row["stock"], row["breakout_date"])
            self.register.see_sector(row["stock"], nz.word(row.get("sector")), nz.word(row.get("industry")))
        # The ISIN changes the studies met: recorded as aliases only where the company is already
        # known, so a hand-written list can never add a company the data itself does not hold.
        for symbol, old_isin, new_isin in ISIN_CHANGES:
            try:
                self.register.key_for_symbol(symbol)
            except KeyError:
                continue
            for isin in (old_isin, new_isin):
                try:
                    self.register.key_for_isin(isin)
                except KeyError:
                    self.register.see_isin(symbol, isin)

    def _write_companies(self) -> None:
        for key, company in sorted(self.register.resolve().items()):
            self.pack.add("company", {
                "company_key": key, "display_name": key, "sector": company.sector,
                "industry": company.industry, "created_at": IMPORTED_AT,
            })
            for row in alias_rows(company):
                self.pack.add("company_alias", row)

    def company_of(self, symbol: str) -> str:
        return self.register.key_for_symbol(symbol)

    def locator_for(self, file_path: str | None, symbol: str, period_end: str, basis: str) -> str:
        """Where a results filing is kept, or the one canonical name for an absent XBRL file."""
        return _results_locator(file_path, symbol, period_end, basis)

    def company_if_known(self, symbol: str) -> str | None:
        """The company, or None when nothing in the data names it.

        A corporate action is only loaded for a company the store otherwise holds. An action on its
        own would create a company with no filings and no answers, which is a row the screens can
        never show and a count nobody can explain.
        """
        try:
            return self.register.key_for_symbol(symbol)
        except KeyError:
            return None

    # --- raw facts --------------------------------------------------------

    def _load_results_filings(self) -> None:
        """Every results filing, keyed on the XBRL file it was read from.

        A filing with no XBRL file still exists — the release was listed — so it gets one canonical
        locator, `(no XBRL file) <SYMBOL> <period_end> <basis>`, and no facts. Twelve files are
        listed against two periods a year apart with the same profit on both rows: the figures
        belong to one period, so the file loads against the later one and the earlier row is
        refused, with the reason recorded rather than the row dropped.
        """
        urls = {row["file"]: row["xbrl"] for row in self.inputs.rows("manifest") if row["file"]}
        held_back: list[dict[str, str]] = []

        # The 15 companies' own rows first: they are the current answer for the releases they
        # share with the 550's harvest, and the two agree on every profit figure with both.
        rows15 = self.inputs.json("rows4_15")
        for row in rows15:
            period_end = nz.quarter_to_period_end(row["q"])
            self._filing_for_release(
                symbol=row["sym"], period_end=period_end, basis=row["basis"],
                file_path=row["file"] or None, url=urls.get(row["file"]),
                broadcast=row.get("released"), board=row.get("board"),
                quarter_context=row.get("qc"),
                facts={"profit": (nz.lakh_to_rupees(row.get("pat")), "INR")},
            )
        financials = self.inputs.rows("financials")
        # A file listed for two periods belongs to the later one, whichever row comes first.
        latest: dict[str, tuple[str, str, str]] = {}
        for row in financials:
            period_end = nz.dmy_to_iso(row["period_end"])
            basis = nz.basis_of(row["cons"])
            locator = _results_locator(row["file"] or None, row["symbol"], period_end, basis)
            key = (row["symbol"], period_end, basis)
            if locator not in latest or period_end > latest[locator][1]:
                latest[locator] = key
        for row in financials:
            period_end = nz.dmy_to_iso(row["period_end"])
            basis = nz.basis_of(row["cons"])
            locator = _results_locator(row["file"] or None, row["symbol"], period_end, basis)
            owner = latest[locator]
            if owner != (row["symbol"], period_end, basis):
                held_back.append({
                    "symbol": row["symbol"], "period_end": period_end, "basis": basis,
                    "file": row["file"], "loaded_against": owner[1],
                })
                self._source(
                    "nse_results_xbrl",
                    f"(file listed for two periods) {row['symbol']} {period_end} {basis}",
                    outcome="refused",
                    detail=(
                        f"{row['file']} is listed against {owner[1]} as well as {period_end}, with "
                        "the same figures on both rows. The figures belong to one period, so the "
                        f"file is loaded against {owner[1]} and this period's facts are held back "
                        "until the file list is re-read."
                    ),
                )
                continue
            self._filing_for_release(
                symbol=row["symbol"], period_end=period_end, basis=basis,
                file_path=row["file"] or None, url=urls.get(row["file"]),
                broadcast=row.get("broadcast"), board=row.get("board"),
                quarter_context=row.get("quarter_context"),
                facts={
                    "profit": (nz.number(row.get("profit")), "INR"),
                    "revenue": (nz.number(row.get("revenue")), "INR"),
                    "eps": (nz.number(row.get("eps")), "INR_per_share"),
                },
            )
        self._notes["results_filings_held_back"] = held_back

    def _filing_for_release(
        self, *, symbol: str, period_end: str, basis: str, file_path: str | None, url: str | None,
        broadcast: str | None, board: str | None, quarter_context: str | None,
        facts: dict[str, tuple[float | None, str]],
    ) -> str | None:
        locator = _results_locator(file_path, symbol, period_end, basis)
        existing = self._filing_keys.get(locator)
        if existing is not None:
            self._add_facts(existing, facts, quarter_context)
            return existing
        file_source = self._source(
            "nse_results_xbrl", locator,
            published_at=nz.ist_timestamp(broadcast),
            outcome="content" if file_path else "absent",
            detail=url if file_path else "the release was listed with no XBRL file",
        )
        key = self._key("filing")
        self._filing_keys[locator] = key
        self._filing_by_release.setdefault(
            (self.company_of(symbol), period_end, basis), key
        )
        self.pack.add("filing", {
            "filing_key": key, "company_key": self.company_of(symbol), "kind": "results",
            "period_end": period_end,
            "period_months": periods.months_of(quarter_context),
            "basis": basis, "xbrl_format": nz.xbrl_format(file_path), "revision": "original",
            "broadcast_at": nz.ist_timestamp(broadcast),
            "board_date": nz.word(board), "source_key": file_source,
        })
        self._add_facts(key, facts, quarter_context)
        return key

    def _add_facts(
        self, filing_key: str, facts: dict[str, tuple[float | None, str]], quarter_context: str | None
    ) -> None:
        """A fact already read from this filing is not read again; the two sources agree on it."""
        months = periods.months_of(quarter_context)
        for concept, (value, unit) in sorted(facts.items()):
            if value is None:
                continue
            key = (filing_key, concept, "quarter")
            if key in self._facts:
                continue
            self._facts.add(key)
            self.pack.add("filing_fact", {
                "filing_key": filing_key, "concept": concept, "context": "quarter",
                "value": value, "unit": unit,
                "status": "ok" if months else "not_measured",
            })

    def _apply_period_lengths(self) -> None:
        """Give each listed filing the length its figures really cover (`periods.py`).

        Runs once every filing is in, and after the other `source` rows, so the keys of everything
        that is not corrected stay as they were. A listed row that is not exactly one filing stops
        the build: a correction that lands nowhere, or on the wrong filing, must not pass silently.
        """
        self._period_source = self._source(
            "study_file", periods.LOCATOR, sha256=sha256_file(self._period_list),
            detail="the results filings whose period had to be settled, each with its evidence",
        )
        filings: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for row in self.pack.table("filing"):
            if row["kind"] == "results":
                filings.setdefault((row["company_key"], row["period_end"], row["basis"]), []).append(row)
        facts: dict[str, list[dict[str, Any]]] = {}
        for row in self.pack.table("filing_fact"):
            facts.setdefault(row["filing_key"], []).append(row)

        for entry in periods.read_list(self._period_list):
            company = self.company_if_known(entry.symbol)
            matches = filings.get((company or "", entry.period_end, entry.basis), [])
            if len(matches) != 1:
                raise ValueError(
                    f"{self._period_list.name}: {entry.name} matches {len(matches)} filings, not one"
                )
            filing = matches[0]
            locator = _results_locator(entry.file, entry.symbol, entry.period_end, entry.basis)
            if self._filing_keys.get(locator) != filing["filing_key"]:
                raise ValueError(
                    f"{self._period_list.name}: {entry.name} was not read from {entry.file}"
                )
            key = (filing["company_key"], f"release/{entry.period_end}/{entry.basis}")
            own = facts.get(filing["filing_key"], [])
            self._periods[key] = entry
            self._period_stored[key] = {fact["concept"]: fact["value"] for fact in own}
            if entry.cls == "quarter":
                continue
            filing["period_months"] = periods.MONTHS[entry.cls]
            for fact in own:
                if entry.cls != "held_back":
                    self.pack.add("filing_fact", dict(fact, context="ytd"))
                fact["value"] = None
                fact["status"] = "held_back" if entry.cls == "held_back" else "not_in_filing"

    def period_length_of(self, company_key: str, subject: str) -> periods.PeriodLength | None:
        """The listed filing behind this release, if its period had to be settled."""
        return self._periods.get((company_key, subject))

    def _record_period_lengths(self) -> None:
        """Say what was settled and why: on the release's answer, or as a `source` row without one."""
        answers = {
            (row["company_key"], row["subject"]): row["result_key"]
            for row in self.pack.table("result") if row["check_id"] == "results_quality"
        }
        by_class: dict[str, int] = {}
        for key, entry in self._periods.items():
            by_class[entry.cls] = by_class.get(entry.cls, 0) + 1
            stored = self._period_stored[key]
            result_key = answers.get(key)
            if result_key is not None:
                self.pack.add("result_input", {
                    "result_key": result_key, "kind": "source", "ref_key": self._period_source,
                })
                for correction in entry.corrections(stored):
                    self.pack.add("import_correction", dict(correction, result_key=result_key))
                continue
            figures = ", ".join(f"{name} {value!r}" for name, value in sorted(stored.items()))
            self._source(
                "nse_results_xbrl", f"(period length settled) {entry.name}",
                outcome="refused" if entry.cls == "held_back" else "content",
                detail=f"{entry.file}: {entry.why}. First imported as: {figures}",
            )
        self._notes["period_lengths_settled"] = by_class

    def _load_shareholding_filings(self) -> None:
        """The 515 companies' shareholding filings: one filing per file, which is their only key.

        (symbol, quarter) is not unique — 16 company-quarters were filed twice — and neither is
        (symbol, as_of). The file is, so the file is the key, and "current for a quarter" means the
        latest broadcast for it.
        """
        for symbol, file in self.inputs.shp_files():
            company_key = self.company_of(symbol)
            for entry in json.loads(file.read_text(encoding="utf-8")):
                locator = RAW_SHP + (entry.get("file") or "").removeprefix("shp_xbrl/")
                if not entry.get("file"):
                    locator = (
                        f"(no XBRL file) {symbol} {entry.get('quarter')} shareholding "
                        f"{entry.get('broadcast')}"
                    )
                file_source = self._source(
                    "nse_shp_xbrl", locator,
                    published_at=nz.ist_timestamp(entry.get("broadcast")),
                    outcome="content" if entry.get("file") else "absent",
                    detail=nz.word(entry.get("schema")),
                )
                key = self._key("filing")
                self.pack.add("filing", {
                    "filing_key": key, "company_key": company_key, "kind": "shareholding",
                    "period_end": nz.iso_date(entry["quarter"]), "period_months": None,
                    "basis": None, "xbrl_format": None,
                    "revision": "revised" if (entry.get("revised") or "N").upper().startswith("R") else "original",
                    "broadcast_at": nz.ist_timestamp(entry.get("broadcast")),
                    "board_date": None, "source_key": file_source,
                })
                self.pack.add("shareholding", {
                    "filing_key": key, "as_of": nz.word(entry.get("as_of")),
                    "total_shares": nz.number(entry.get("total_shares")),
                    "promoter_shares": nz.number(entry.get("promoter_shares")),
                    "promoter_pct": _promoter_pct(entry),
                    "public_pct": nz.as_percent(nz.number(entry.get("public_pct_listing"))),
                    "enc_status": entry.get("enc_status") or "no_file",
                    "enc_shares": nz.number(entry.get("enc_shares")),
                    "pledge_shares": nz.number(entry.get("pledge_shares")),
                    "ndu_shares": nz.number(entry.get("ndu_shares")),
                    "other_enc_shares": nz.number(entry.get("other_enc_shares")),
                    "taxonomy": nz.word(entry.get("schema")),
                })
                self._share_counts.add(
                    symbol, nz.word(entry.get("as_of")), nz.word(entry.get("broadcast")),
                    nz.number(entry.get("total_shares")),
                )

    def _load_corporate_actions(self) -> None:
        """The actions the studies hand-coded, and the ISIN changes they met inside their own data.

        NSE's own corporate-action list on disk starts 1 August 2025, and the dividend and
        split/bonus event files behind the studies' aggregate counts were not recovered — only the
        counts survive, and those are recorded in the manifest rather than invented as rows here.
        """
        source = self._source(
            "nse_ca_list", "results-reaction-18-v4/scripts/factors.py:15",
            detail="the three splits and bonuses the 15 companies' releases run across, hand-coded "
                   "by the study because NSE's list on disk starts 1 August 2025",
        )
        skipped: list[str] = []
        for action in HAND_CODED:
            company_key = self.company_if_known(action.symbol)
            if company_key is None:
                skipped.append(f"{action.symbol} {action.ex_date} {action.kind}")
                continue
            self.pack.add("corporate_action", {
                "company_key": company_key, "ex_date": action.ex_date,
                "kind": action.kind, "ratio_num": action.factor, "ratio_den": 1.0,
                "amount": None, "detail": action.detail, "source_key": source,
            })
        isin_source = self._source(
            "nse_ca_list", "breakout-investigation-62/report.md:217",
            detail="three stocks changed ISIN inside the studies' own data",
        )
        for symbol, old_isin, new_isin in ISIN_CHANGES:
            company_key = self.company_if_known(symbol)
            if company_key is None:
                skipped.append(f"{symbol} isin_change")
                continue
            valid_to = next(
                (
                    row["valid_to"]
                    for row in self.pack.table("company_alias")
                    if row["company_key"] == company_key and row["kind"] == "isin"
                    and row["value"] == old_isin
                ),
                None,
            )
            self.pack.add("corporate_action", {
                "company_key": company_key, "ex_date": valid_to or "2026-11-09",
                "kind": "isin_change", "ratio_num": None, "ratio_den": None, "amount": None,
                "detail": f"{old_isin} became {new_isin}", "source_key": isin_source,
            })
        self._notes["corporate_actions_skipped_no_company"] = skipped

    # --- check definitions ------------------------------------------------

    def _write_check_defs(self) -> None:
        for check_id, (title, order, params) in CHECKS.items():
            for study_id in _STUDIES_PER_CHECK[check_id]:
                version = f"study:{study_id}"
                self._check_versions[(check_id, study_id)] = version
                self.pack.add("check_def", {
                    "check_id": check_id, "version": version, "title": title,
                    "card_order": order,
                    "params": json.dumps(params, sort_keys=True, separators=(",", ":")),
                    "code_sha": None,
                })
        for row in measures.rows():
            self.pack.add("measure_def", row)

    def params_for(self, check_id: str) -> str:
        return json.dumps(CHECKS[check_id][2], sort_keys=True, separators=(",", ":"))

    # --- answers ----------------------------------------------------------

    def _write_answers(self) -> None:
        """One pass per study file, in the order that settles which answer is the current one."""
        from .answers import (
            breakout_scan_answers, events_answers, investigation_answers, long_history_answers,
            rows15_answers,
        )

        rows15_answers(self)
        events_answers(self)
        breakout_scan_answers(self)
        long_history_answers(self)
        investigation_answers(self)

    # --- finishing --------------------------------------------------------

    def _write_runs(self) -> None:
        for run in self._runs.values():
            study_id = run.study_id
            self.pack.add("seed_run", {
                "run_key": run.key, "company_key": run.company_key, "check_id": run.check_id,
                "version": self._check_versions[(run.check_id, study_id)], "origin": "study_import",
                "study_id": study_id, "status": "done", "reason": None,
                "data_as_of": run.data_as_of, "started_at": IMPORTED_AT,
                "finished_at": IMPORTED_AT, "params": self.params_for(run.check_id),
            })

    def _write_evidence(self) -> None:
        for row in evidence_mod.rows(EVIDENCE_PACK):
            self.pack.add("evidence", row)

    def _write_manifest(self) -> None:
        self.pack.manifest = {
            "seed_version": self.version,
            "imported_at": IMPORTED_AT,
            "evidence_pack": EVIDENCE_PACK,
            "built_by": "tipcheckseed",
            "generator_sha256": _generator_sha256(),
            "inputs": [
                {
                    "name": spec.name,
                    "tier": spec.tier,
                    "path": spec.path,
                    "study_id": spec.study_id,
                    "what": spec.what,
                    **_file_stat(self.inputs.path(spec.name)),
                }
                for spec in INPUTS
            ] + [{
                "name": "period_lengths", "tier": "committed", "path": periods.LOCATOR,
                "study_id": "period-lengths",
                "what": "the results filings whose period had to be settled, with the evidence",
                **_file_stat(self._period_list),
            }],
            "notes": self._notes,
        }


def _promoter_pct(entry: dict[str, Any]) -> float | None:
    """The promoters' share as percent. The files carry both 33.98 and 0.3398, in one record."""
    for key in ("promoter_pct_calc", "promoter_pct_listing", "promoter_pct_xbrl"):
        value = nz.number(entry.get(key))
        if value is not None:
            return nz.as_percent(value)
    return None


def _results_locator(file_path: str | None, symbol: str, period_end: str, basis: str) -> str:
    if file_path:
        return RAW_RESULTS + file_path.removeprefix("xbrl/")
    return f"(no XBRL file) {symbol} {period_end} {basis}"


def _file_stat(path: Path) -> dict[str, Any]:
    if path.is_dir():
        files = sorted(p for p in path.glob("*.json") if not p.name.startswith("._"))
        return {
            "files": len(files),
            "bytes": sum(p.stat().st_size for p in files),
            "sha256": _dir_sha256(files),
        }
    return {"bytes": path.stat().st_size, "sha256": sha256_file(path)}


def _dir_sha256(files: list[Path]) -> str:
    import hashlib

    digest = hashlib.sha256()
    for file in files:
        digest.update(file.name.encode("utf-8"))
        digest.update(sha256_file(file).encode("ascii"))
    return digest.hexdigest()


def _generator_sha256() -> str:
    """The builder's own code, hashed, so a pack says which build wrote it."""
    import hashlib

    here = Path(__file__).parent
    digest = hashlib.sha256()
    for file in sorted(here.glob("*.py")):
        digest.update(file.name.encode("utf-8"))
        digest.update(sha256_file(file).encode("ascii"))
    return digest.hexdigest()


_STUDIES_PER_CHECK: dict[str, tuple[str, ...]] = {
    "results_quality": ("results-reaction-18-v4-forward", "weighted-selection-breakout"),
    "price_reaction": ("results-reaction-18-v4-forward", "weighted-selection-breakout"),
    "shareholding": ("results-reaction-18-v5",),
    "breakouts": ("breakout-scan", "breakout-long-history"),
    "vs_market": ("results-reaction-18-v4-forward", "weighted-selection-breakout"),
    "valuation": ("results-reaction-18-v4-forward", "weighted-selection-breakout"),
    "balance_sheet": ("results-reaction-18-v4-forward", "weighted-selection-breakout"),
    "risks_news": ("results-reaction-18-v4-forward",),
    "breakout_gates": ("breakout-investigation-62",),
}


def build_seed(staged: str | Path, recovered: str | Path, *, version: str = SEED_VERSION) -> SeedPack:
    """Read the studies' files from the two trees given and return the pack to write."""
    return Builder(Inputs(staged, recovered), version=version).run()
