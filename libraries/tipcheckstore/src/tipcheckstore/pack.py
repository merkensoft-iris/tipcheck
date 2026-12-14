"""The seed pack: one CSV per table, a `MANIFEST.json` and a `SHA256SUMS`.

CSV because the pack is committed and reviewed: it diffs, it reads by eye, and it needs no
dependency to open. It is the only contract between the seed builder, which runs once where the
studies' own files are, and the store, which never sees those files.

A pack carries its own *keys* rather than database ids: `company_key`, `source_key`,
`filing_key`, `result_key`, `run_key`. The loader maps each to the id the store gives it, so the
same pack loads into a fresh database and into one that already holds it — the second time
writing nothing (`loadseed`).

Writing is deterministic: every table is sorted, no wall clock is recorded anywhere, and so
building the pack twice from the same inputs gives a byte-identical `SHA256SUMS`.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

MANIFEST = "MANIFEST.json"
SUMS = "SHA256SUMS"

# table name -> columns, in the order they are written. The order is the file format.
TABLES: dict[str, tuple[str, ...]] = {
    "company": ("company_key", "display_name", "sector", "industry", "created_at"),
    "company_alias": ("company_key", "kind", "value", "valid_from", "valid_to", "source_key"),
    "source": (
        "source_key", "kind", "locator", "sha256", "published_at", "fetched_at", "outcome", "detail",
    ),
    "filing": (
        "filing_key", "company_key", "kind", "period_end", "period_months", "basis", "xbrl_format",
        "revision", "broadcast_at", "board_date", "source_key",
    ),
    "filing_fact": ("filing_key", "concept", "context", "value", "unit", "status"),
    "shareholding": (
        "filing_key", "as_of", "total_shares", "promoter_shares", "promoter_pct", "public_pct",
        "enc_status", "enc_shares", "pledge_shares", "ndu_shares", "other_enc_shares", "taxonomy",
    ),
    "corporate_action": (
        "company_key", "ex_date", "kind", "ratio_num", "ratio_den", "amount", "detail", "source_key",
    ),
    "news_item": (
        "news_key", "company_key", "published_at", "subject", "title", "url", "categories",
        "source_key",
    ),
    "check_def": ("check_id", "version", "title", "card_order", "params", "code_sha"),
    "measure_def": ("name", "label", "unit", "check_id", "description"),
    "evidence": (
        "evidence_id", "check_id", "applies_when", "statement", "rate", "n", "base_rate",
        "universe", "study_id", "source_ref", "pack_version",
    ),
    "seed_run": (
        "run_key", "company_key", "check_id", "version", "origin", "study_id", "status", "reason",
        "data_as_of", "started_at", "finished_at", "params",
    ),
    "result": (
        "result_key", "run_key", "company_key", "check_id", "subject", "subject_date", "code",
        "text", "status", "reason", "computed_at",
    ),
    "measure": ("result_key", "name", "value", "text", "status", "reason"),
    "result_input": ("result_key", "kind", "ref_key"),
    "import_correction": (
        "result_key", "name", "action", "as_imported", "corrected", "rule", "why", "evidence",
        "source_ref",
    ),
}


class PackError(RuntimeError):
    """The pack on disk does not match its own `SHA256SUMS`, or is missing a table."""


@dataclass
class SeedPack:
    """A pack in memory: one list of row dicts per table, plus the manifest."""

    version: str
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)

    def table(self, name: str) -> list[dict[str, Any]]:
        return self.rows.setdefault(name, [])

    def add(self, name: str, row: dict[str, Any]) -> None:
        if name not in TABLES:
            raise KeyError(f"{name} is not a seed table")
        self.table(name).append(row)

    def counts(self) -> dict[str, int]:
        return {name: len(self.rows.get(name, ())) for name in TABLES}


def write_pack(pack: SeedPack, out_dir: str | Path, *, sort_keys: dict[str, Sequence[str]] | None = None) -> Path:
    """Write `pack` to `out_dir`, sorted and hashed. Returns the directory."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sort_keys = sort_keys or {}
    for name, columns in TABLES.items():
        rows = pack.rows.get(name, [])
        key = tuple(sort_keys.get(name, columns))
        rows = sorted(rows, key=lambda row: tuple(_sortable(row.get(c)) for c in key))
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(columns)
            for row in rows:
                writer.writerow([_cell(row.get(column)) for column in columns])
    manifest = dict(pack.manifest)
    manifest["seed_version"] = pack.version
    manifest["tables"] = {name: len(pack.rows.get(name, [])) for name in TABLES}
    (out / MANIFEST).write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    names = sorted([f"{name}.csv" for name in TABLES] + [MANIFEST])
    (out / SUMS).write_text(
        "".join(f"{sha256_file(out / name)}  {name}\n" for name in names), encoding="utf-8"
    )
    return out


def read_pack(pack_dir: str | Path, *, verify: bool = True) -> SeedPack:
    """Read a pack from disk, checking it against its own `SHA256SUMS` unless told not to."""
    path = Path(pack_dir)
    if verify:
        verify_pack(path)
    manifest = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
    pack = SeedPack(version=manifest.get("seed_version", path.name), manifest=manifest)
    for name, columns in TABLES.items():
        file = path / f"{name}.csv"
        if not file.exists():
            raise PackError(f"{file} is missing from the seed pack")
        with file.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != columns:
                raise PackError(f"{file} has columns {reader.fieldnames}, expected {list(columns)}")
            pack.rows[name] = list(reader)
    return pack


def verify_pack(pack_dir: str | Path) -> None:
    """Raise unless every file listed in `SHA256SUMS` is present and hashes to what it says."""
    path = Path(pack_dir)
    sums = path / SUMS
    if not sums.exists():
        raise PackError(f"{sums} is missing: a seed pack says what it contains or it is not loaded")
    for line in sums.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, _, name = line.partition("  ")
        file = path / name
        if not file.exists():
            raise PackError(f"{file} is listed in {SUMS} but is not in the pack")
        actual = sha256_file(file)
        if actual != digest:
            raise PackError(f"{name} hashes to {actual}, but {SUMS} says {digest}")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def number(value: Any) -> float | None:
    """A CSV cell as a number, with the empty cell meaning "not there" rather than 0."""
    if value is None or value == "":
        return None
    return float(value)


def integer(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def text(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        # repr() round-trips exactly and is stable across runs, so the pack stays byte-identical.
        return repr(value)
    return str(value)


def _sortable(value: Any) -> tuple[int, float, str]:
    """Sort None first, then numbers by value, then text — total and stable across runs."""
    if value is None or value == "":
        return (0, 0.0, "")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (1, float(value), "")
    return (2, 0.0, str(value))


def rows_of(pack: SeedPack, name: str) -> Iterable[dict[str, Any]]:
    return pack.rows.get(name, [])
