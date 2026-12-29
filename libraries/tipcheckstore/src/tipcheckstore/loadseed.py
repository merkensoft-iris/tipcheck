"""The seed load, first or newer: the committed seed pack, through the save routine, as `study_import` runs.

The seed is not special-cased anywhere. Every answer it carries goes through `save_run`, so it
obeys the same rules a later app run does — which is what makes the second load a no-op: the
same inputs give the same digest, every answer is a cache hit, and no `check_run` row is added.

A newer seed replaces only answers still written by a `study_import` run; it never touches an
answer a recompute or the app has since written, nor the audit trail, nor saved checks.

A load is one transaction: it lands whole, or a failure or a kill leaves the store as it was.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from . import pack as packmod
from .migrate import schema_meta, set_schema_meta
from .save import Answer, Correction, Measure, RunSpec, save_run


@dataclass
class LoadOutcome:
    """What the load did, in the terms the acceptance list and screen 5 both use."""

    seed_version: str
    companies: int = 0
    aliases: int = 0   # alias rows the pack carried, new or already held
    sources: int = 0
    filings: int = 0
    runs: int = 0
    added: int = 0
    overwritten: int = 0
    kept: int = 0
    skipped: int = 0


def load_seed(conn: sqlite3.Connection, pack_dir: str | Path, *, verify: bool = True) -> LoadOutcome:
    """Load the pack at `pack_dir` into `conn`, and record which seed the store was built from."""
    pack = packmod.read_pack(pack_dir, verify=verify)
    with _one_transaction(conn) as joined:
        return _load(joined, pack, Path(pack_dir).name)


def load_newer_seed(conn: sqlite3.Connection, pack_dir: str | Path) -> LoadOutcome | None:
    """Load the pack only if its version is newer than the store's; None when it is not.

    Raises `ValueError` when the two versions differ and either is not of the known form.
    """
    manifest = json.loads((Path(pack_dir) / packmod.MANIFEST).read_text(encoding="utf-8"))
    if not _is_newer(manifest["seed_version"], schema_meta(conn, "seed_version")):
        return None
    pack = packmod.read_pack(pack_dir)
    with _one_transaction(conn) as joined:
        # Asked again now that no one else can write: another process may have loaded one meanwhile.
        if not _is_newer(pack.version, schema_meta(conn, "seed_version")):
            return None
        return _load(joined, pack, Path(pack_dir).name)


def _is_newer(version: str, held: str | None) -> bool:
    return version != held and _version_key(version) > _version_key(held)


def _version_key(version: str | None) -> tuple[int, ...]:
    """"2026-12-v10" as (2026, 12, 10), so v10 comes after v9."""
    match = re.fullmatch(r"([0-9]{4})-([0-9]{2})-v([0-9]+)", version or "")
    if match is None:
        raise ValueError(f"seed version {version!r} is not of the form 2026-12-v1")
    return tuple(int(part) for part in match.groups())


class _Joined:
    """The connection inside `_one_transaction`: a `with conn:` block joins it and commits nothing."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def __enter__(self) -> _Joined:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@contextmanager
def _one_transaction(conn: sqlite3.Connection) -> Iterator[_Joined]:
    conn.execute("BEGIN IMMEDIATE")
    with conn:
        yield _Joined(conn)


def _load(conn, pack: packmod.SeedPack, pack_name: str) -> LoadOutcome:
    out = LoadOutcome(seed_version=pack.version)

    company_ids = _load_companies(conn, pack, out)
    source_ids = _load_sources(conn, pack, out)
    _load_aliases(conn, pack, company_ids, source_ids, out)
    filing_ids = _load_filings(conn, pack, company_ids, source_ids, out)
    _load_filing_facts(conn, pack, filing_ids)
    _load_shareholding(conn, pack, filing_ids)
    _load_corporate_actions(conn, pack, company_ids, source_ids)
    _load_news(conn, pack, company_ids, source_ids)
    _load_definitions(conn, pack)
    _load_evidence(conn, pack)
    _load_answers(conn, pack, company_ids, source_ids, filing_ids, out)

    with conn:
        set_schema_meta(conn, "seed_version", pack.version)
        set_schema_meta(conn, "seed_loaded_from", pack_name)
    return out


# --- identity and provenance ---------------------------------------------


def _load_companies(conn, pack, out) -> dict[str, int]:
    """Companies are matched on their aliases, so a second load finds the same rows."""
    alias_by_company: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pack.rows.get("company_alias", []):
        alias_by_company[row["company_key"]].append(row)
    ids: dict[str, int] = {}
    with conn:
        for row in pack.rows.get("company", []):
            key = row["company_key"]
            existing = None
            for alias in alias_by_company.get(key, []):
                found = conn.execute(
                    "SELECT company_id FROM company_alias WHERE kind = ? AND value = ?",
                    (alias["kind"], alias["value"]),
                ).fetchone()
                if found is not None:
                    existing = int(found["company_id"])
                    break
            if existing is None:
                cur = conn.execute(
                    "INSERT INTO company (display_name, sector, industry, created_at)"
                    " VALUES (?,?,?,?)",
                    (
                        row["display_name"],
                        packmod.text(row["sector"]),
                        packmod.text(row["industry"]),
                        row["created_at"],
                    ),
                )
                existing = int(cur.lastrowid)
                out.companies += 1
            ids[key] = existing
    return ids


def _load_sources(conn, pack, out) -> dict[str, int]:
    ids: dict[str, int] = {}
    with conn:
        for row in pack.rows.get("source", []):
            found = conn.execute(
                "SELECT source_id FROM source WHERE kind = ? AND locator = ?"
                "   AND ifnull(sha256,'') = ifnull(?,'') AND fetched_at = ?",
                (row["kind"], row["locator"], packmod.text(row["sha256"]), row["fetched_at"]),
            ).fetchone()
            if found is None:
                cur = conn.execute(
                    "INSERT INTO source (kind, locator, sha256, published_at, fetched_at, outcome,"
                    " detail) VALUES (?,?,?,?,?,?,?)",
                    (
                        row["kind"],
                        row["locator"],
                        packmod.text(row["sha256"]),
                        packmod.text(row["published_at"]),
                        row["fetched_at"],
                        row["outcome"],
                        packmod.text(row["detail"]),
                    ),
                )
                source_id = int(cur.lastrowid)
                out.sources += 1
            else:
                source_id = int(found["source_id"])
            ids[row["source_key"]] = source_id
    return ids


def _load_aliases(conn, pack, company_ids, source_ids, out) -> None:
    """A later seed may widen an alias's dates; it never drops one the store already holds."""
    rows = pack.rows.get("company_alias", [])
    with conn:
        conn.executemany(
            "INSERT INTO company_alias (company_id, kind, value, valid_from, valid_to,"
            " source_id) VALUES (?,?,?,?,?,?) ON CONFLICT (kind, value, company_id) DO UPDATE"
            " SET valid_from = excluded.valid_from, valid_to = excluded.valid_to",
            [
                (
                    company_ids[row["company_key"]],
                    row["kind"],
                    row["value"],
                    packmod.text(row["valid_from"]),
                    packmod.text(row["valid_to"]),
                    source_ids.get(row["source_key"]),
                )
                for row in rows
            ],
        )
    out.aliases = len(rows)


# --- raw facts ------------------------------------------------------------


def _load_filings(conn, pack, company_ids, source_ids, out) -> dict[str, int]:
    ids: dict[str, int] = {}
    with conn:
        for row in pack.rows.get("filing", []):
            source_id = source_ids[row["source_key"]]
            found = conn.execute(
                "SELECT filing_id FROM filing WHERE source_id = ?", (source_id,)
            ).fetchone()
            if found is None:
                cur = conn.execute(
                    "INSERT INTO filing (company_id, kind, period_end, period_months, basis,"
                    " xbrl_format, revision, broadcast_at, board_date, source_id)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        company_ids[row["company_key"]],
                        row["kind"],
                        row["period_end"],
                        packmod.integer(row["period_months"]),
                        packmod.text(row["basis"]),
                        packmod.text(row["xbrl_format"]),
                        row["revision"] or "original",
                        packmod.text(row["broadcast_at"]),
                        packmod.text(row["board_date"]),
                        source_id,
                    ),
                )
                filing_id = int(cur.lastrowid)
                out.filings += 1
            else:
                filing_id = int(found["filing_id"])
                # A newer pack may have settled how long a period the filing covers.
                months = packmod.integer(row["period_months"])
                conn.execute(
                    "UPDATE filing SET period_months = ?"
                    " WHERE filing_id = ? AND period_months IS NOT ?",
                    (months, filing_id, months),
                )
            ids[row["filing_key"]] = filing_id
    return ids


def _load_filing_facts(conn, pack, filing_ids) -> None:
    with conn:
        conn.executemany(
            "INSERT INTO filing_fact (filing_id, concept, context, value, unit, status)"
            " VALUES (?,?,?,?,?,?) ON CONFLICT (filing_id, concept, context) DO UPDATE"
            " SET value = excluded.value, unit = excluded.unit, status = excluded.status",
            [
                (
                    filing_ids[row["filing_key"]],
                    row["concept"],
                    row["context"],
                    packmod.number(row["value"]),
                    row["unit"],
                    row["status"],
                )
                for row in pack.rows.get("filing_fact", [])
            ],
        )


def _load_shareholding(conn, pack, filing_ids) -> None:
    columns = (
        "as_of", "total_shares", "promoter_shares", "promoter_pct", "public_pct", "enc_status",
        "enc_shares", "pledge_shares", "ndu_shares", "other_enc_shares", "taxonomy",
    )
    numeric = {
        "total_shares", "promoter_shares", "promoter_pct", "public_pct", "enc_shares",
        "pledge_shares", "ndu_shares", "other_enc_shares",
    }
    assignments = ", ".join(f"{c} = excluded.{c}" for c in columns)
    with conn:
        conn.executemany(
            f"INSERT INTO shareholding (filing_id, {', '.join(columns)})"
            f" VALUES ({','.join('?' * (len(columns) + 1))})"
            f" ON CONFLICT (filing_id) DO UPDATE SET {assignments}",
            [
                (
                    filing_ids[row["filing_key"]],
                    *[
                        packmod.number(row[c]) if c in numeric else
                        (row[c] if c == "enc_status" else packmod.text(row[c]))
                        for c in columns
                    ],
                )
                for row in pack.rows.get("shareholding", [])
            ],
        )


def _load_corporate_actions(conn, pack, company_ids, source_ids) -> None:
    with conn:
        for row in pack.rows.get("corporate_action", []):
            conn.execute(
                "INSERT INTO corporate_action (company_id, ex_date, kind, ratio_num, ratio_den,"
                " amount, detail, source_id) VALUES (?,?,?,?,?,?,?,?)"
                " ON CONFLICT (company_id, ex_date, kind, source_id) DO UPDATE"
                " SET ratio_num = excluded.ratio_num, ratio_den = excluded.ratio_den,"
                "     amount = excluded.amount, detail = excluded.detail",
                (
                    company_ids[row["company_key"]],
                    row["ex_date"],
                    row["kind"],
                    packmod.number(row["ratio_num"]),
                    packmod.number(row["ratio_den"]),
                    packmod.number(row["amount"]),
                    packmod.text(row["detail"]),
                    source_ids[row["source_key"]],
                ),
            )


def _load_news(conn, pack, company_ids, source_ids) -> None:
    with conn:
        for row in pack.rows.get("news_item", []):
            company_id = company_ids[row["company_key"]]
            found = conn.execute(
                "SELECT news_id FROM news_item WHERE company_id = ? AND published_at = ?"
                "   AND ifnull(title,'') = ifnull(?,'') AND ifnull(url,'') = ifnull(?,'')",
                (company_id, row["published_at"], packmod.text(row["title"]), packmod.text(row["url"])),
            ).fetchone()
            if found is not None:
                continue
            conn.execute(
                "INSERT INTO news_item (company_id, published_at, subject, title, url, categories,"
                " source_id) VALUES (?,?,?,?,?,?,?)",
                (
                    company_id,
                    row["published_at"],
                    packmod.text(row["subject"]),
                    packmod.text(row["title"]),
                    packmod.text(row["url"]),
                    packmod.text(row["categories"]),
                    source_ids[row["source_key"]],
                ),
            )


def _load_definitions(conn, pack) -> None:
    with conn:
        conn.executemany(
            "INSERT INTO check_def (check_id, version, title, card_order, params, code_sha)"
            " VALUES (?,?,?,?,?,?) ON CONFLICT (check_id, version) DO UPDATE"
            " SET title = excluded.title, card_order = excluded.card_order,"
            "     params = excluded.params, code_sha = excluded.code_sha",
            [
                (
                    row["check_id"],
                    row["version"],
                    row["title"],
                    packmod.integer(row["card_order"]),
                    packmod.text(row["params"]),
                    packmod.text(row["code_sha"]),
                )
                for row in pack.rows.get("check_def", [])
            ],
        )
        conn.executemany(
            "INSERT INTO measure_def (name, label, unit, check_id, description) VALUES (?,?,?,?,?)"
            " ON CONFLICT (name) DO UPDATE SET label = excluded.label, unit = excluded.unit,"
            " check_id = excluded.check_id, description = excluded.description",
            [
                (row["name"], row["label"], row["unit"], row["check_id"], packmod.text(row["description"]))
                for row in pack.rows.get("measure_def", [])
            ],
        )


def _load_evidence(conn, pack) -> None:
    columns = (
        "check_id", "applies_when", "statement", "rate", "n", "base_rate", "universe", "study_id",
        "source_ref", "pack_version",
    )
    assignments = ", ".join(f"{c} = excluded.{c}" for c in columns)
    with conn:
        conn.executemany(
            f"INSERT INTO evidence (evidence_id, {', '.join(columns)})"
            f" VALUES ({','.join('?' * (len(columns) + 1))})"
            f" ON CONFLICT (evidence_id) DO UPDATE SET {assignments}",
            [
                (
                    row["evidence_id"],
                    row["check_id"],
                    row["applies_when"],
                    row["statement"],
                    packmod.number(row["rate"]),
                    packmod.integer(row["n"]),
                    packmod.number(row["base_rate"]),
                    packmod.text(row["universe"]),
                    row["study_id"],
                    row["source_ref"],
                    row["pack_version"],
                )
                for row in pack.rows.get("evidence", [])
            ],
        )


# --- the answers, through the save routine --------------------------------


def _load_answers(conn, pack, company_ids, source_ids, filing_ids, out) -> None:
    measures: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pack.rows.get("measure", []):
        measures[row["result_key"]].append(row)
    inputs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pack.rows.get("result_input", []):
        inputs[row["result_key"]].append(row)
    corrections: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pack.rows.get("import_correction", []):
        corrections[row["result_key"]].append(row)
    by_run: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pack.rows.get("result", []):
        by_run[row["run_key"]].append(row)

    ref_ids = {"source": source_ids, "filing": filing_ids}
    for run_row in pack.rows.get("seed_run", []):
        run_key = run_row["run_key"]
        company_id = company_ids[run_row["company_key"]]
        spec = RunSpec(
            company_id=company_id,
            check_id=run_row["check_id"],
            version=run_row["version"],
            origin=run_row["origin"],
            started_at=run_row["started_at"],
            study_id=packmod.text(run_row["study_id"]),
            status=run_row["status"],
            reason=packmod.text(run_row["reason"]),
            data_as_of=packmod.text(run_row["data_as_of"]),
            finished_at=packmod.text(run_row["finished_at"]),
            params=packmod.text(run_row["params"]),
        )
        answers = []
        for row in by_run.get(run_key, []):
            key = row["result_key"]
            answers.append(
                Answer(
                    company_id=company_id,
                    check_id=row["check_id"],
                    subject=row["subject"],
                    subject_date=packmod.text(row["subject_date"]),
                    code=packmod.text(row["code"]),
                    text=packmod.text(row["text"]),
                    status=row["status"],
                    reason=packmod.text(row["reason"]),
                    computed_at=packmod.text(row["computed_at"]),
                    measures=[
                        Measure(
                            name=m["name"],
                            value=packmod.number(m["value"]),
                            text=packmod.text(m["text"]),
                            status=m["status"],
                            reason=packmod.text(m["reason"]),
                        )
                        for m in measures.get(key, [])
                    ],
                    inputs=[
                        (i["kind"], ref_ids[i["kind"]][i["ref_key"]]) for i in inputs.get(key, [])
                    ],
                    corrections=[
                        Correction(
                            name=c["name"],
                            action=c["action"],
                            rule=c["rule"],
                            why=c["why"],
                            source_ref=c["source_ref"],
                            as_imported=packmod.number(c["as_imported"]),
                            corrected=packmod.number(c["corrected"]),
                            evidence=packmod.text(c["evidence"]),
                        )
                        for c in corrections.get(key, [])
                    ],
                )
            )
        outcome = save_run(conn, spec, answers)
        if outcome.run_id is not None:
            out.runs += 1
        out.added += outcome.added
        out.overwritten += outcome.overwritten
        out.kept += outcome.kept
        out.skipped += outcome.skipped
