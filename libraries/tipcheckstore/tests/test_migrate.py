"""Opening the store: a fresh file, an existing one, and one from a newer TipCheck."""

import pytest

from tipcheckstore import SCHEMA_VERSION, connect, schema_meta, set_schema_meta
from tipcheckstore.migrate import SchemaTooNew, migrate


def test_a_fresh_file_is_built_and_stamped(tmp_path):
    conn = connect(tmp_path / "t.sqlite")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"result", "measure", "check_run", "result_superseded", "import_correction"} <= tables
    assert conn.execute("SELECT * FROM latest_run").fetchall() == []


def test_foreign_keys_are_on_so_a_lineage_row_cannot_dangle(tmp_path):
    conn = connect(tmp_path / "t.sqlite")
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_meta_round_trips_and_survives_reopening(tmp_path):
    path = tmp_path / "t.sqlite"
    conn = connect(path)
    set_schema_meta(conn, "seed_version", "2026-12-v1")
    conn.commit()
    assert schema_meta(connect(path), "seed_version") == "2026-12-v1"


def test_reopening_does_not_rebuild(tmp_path):
    path = tmp_path / "t.sqlite"
    conn = connect(path)
    conn.execute(
        "INSERT INTO company (display_name, created_at) VALUES ('NAZARA', '2026-12-14')"
    )
    conn.commit()
    assert connect(path).execute("SELECT count(*) FROM company").fetchone()[0] == 1


def test_a_newer_file_is_refused_rather_than_opened(tmp_path):
    path = tmp_path / "t.sqlite"
    conn = connect(path)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    conn.commit()
    with pytest.raises(SchemaTooNew):
        migrate(conn)
