"""The sidecar's contract with the app, against a real sidecar process.

The `seeded` sidecar is started the way the app's first run starts it: no store file yet, so it
builds one from the committed seed pack while `/health` already answers. Its reads are then held to
the Phase 1 figures the store's own tests hold the seed to.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time

import pytest

from sidecartest import ENTRY, SEED_DIR, start
from tipchecksidecar.store import StoreState, open_read, prepare
from tipcheckstore import connect

pytestmark = pytest.mark.skipif(not SEED_DIR.is_dir(), reason="the committed seed pack is not here")

GUARDED = [
    ("GET", "/companies?q=NAZARA"),
    ("GET", "/companies/1"),
    ("GET", "/companies/1/report"),
    ("GET", "/companies/1/held"),
    ("GET", "/companies/1/cards/valuation"),
    ("GET", "/companies/1/latest-runs"),
    ("GET", "/companies/1/history/price_reaction"),
    ("POST", "/companies/1/prices/refresh"),
    ("POST", "/benchmarks/nifty-50/prices/refresh"),
    ("POST", "/companies/1/checks/run"),
    ("GET", "/companies/1/checks"),
    ("GET", "/no-such-route"),
    ("POST", "/shutdown"),
]


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    db = tmp_path_factory.mktemp("userdata") / "tipcheck.sqlite"
    sidecar = start(db, extra=("--watch-stdin",))
    sidecar.first_store = sidecar.wait_store()
    sidecar.db = db
    yield sidecar
    sidecar.stop()


def company_id(sidecar, text: str) -> int:
    status, body = sidecar.call(f"/companies?q={text}")
    assert status == 200, body
    return body["companies"][0]["company_id"]


# --- the handshake and the token ---------------------------------------------


def test_the_ready_line_is_the_first_line_on_stdout(seeded):
    line = json.loads(seeded.ready_line)
    assert line == {"event": "ready", "port": seeded.port}
    assert isinstance(line["port"], int) and line["port"] > 0


def test_health_is_open_and_says_where_the_store_is(seeded):
    status, body = seeded.call("/health", token=None)
    assert status == 200
    assert body["status"] == "ok"
    assert body["store"]["state"] == "ready"
    assert body["store"]["seed_version"] == SEED_DIR.name


@pytest.mark.parametrize("method,path", GUARDED)
@pytest.mark.parametrize("token", [None, "", "wrong" * 13])
def test_everything_else_refuses_a_request_without_the_token(seeded, method, path, token):
    status, body = seeded.call(path, method=method, token=token)
    assert status == 401
    assert body["error"] == "unauthorized"
    assert seeded.proc.poll() is None, "an unauthorised /shutdown must not stop the sidecar"


def test_the_sidecar_refuses_to_start_without_a_token(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(ENTRY), "--db", str(tmp_path / "x.sqlite"), "--seed", str(SEED_DIR)],
        capture_output=True, text=True, timeout=30,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert proc.returncode == 2
    assert proc.stdout == "", "no ready line without a token"
    assert not (tmp_path / "x.sqlite").exists()


def test_a_wrong_method_is_refused(seeded):
    assert seeded.call("/shutdown")[0] == 405
    assert seeded.call("/companies?q=NAZARA", method="POST")[0] == 405


# --- the first run: the store under user data, built from the seed ---------------------------


def test_the_first_run_builds_the_store_from_the_seed(seeded):
    assert seeded.first_store["built_from_seed"] is True
    assert seeded.db.is_file()
    leftovers = [p.name for p in seeded.db.parent.iterdir() if ".preparing" in p.name]
    assert leftovers == [], "the partial file is renamed into place, never left beside it"


def test_a_second_start_reads_the_store_already_there(seeded, tmp_path):
    again = start(seeded.db)
    try:
        store = again.wait_store(timeout=30)
        assert store["built_from_seed"] is False
        assert again.call("/companies?q=NAZARA")[0] == 200
    finally:
        assert again.stop() == 0


HONASA_MONTHS = (
    "SELECT period_months FROM filing f JOIN company_alias a USING (company_id)"
    " WHERE a.value = 'HONASA' AND f.kind = 'results' AND f.period_end = '2025-09-30'"
)


@pytest.fixture
def older(seeded, tmp_path):
    """A store on an older seed, with one filing's length as that seed had it and prices pulled."""
    db = tmp_path / "tipcheck.sqlite"
    source, conn = connect(seeded.db), connect(db)
    source.backup(conn)
    source.close()
    with conn:
        conn.execute("UPDATE schema_meta SET value = '2026-12-v1' WHERE key = 'seed_version'")
        conn.execute(
            "UPDATE filing SET period_months = 3 WHERE filing_id ="
            f" ({HONASA_MONTHS.replace('period_months', 'filing_id', 1)})"
        )
        conn.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
            " VALUES ('NSE_EQ|X', 'upstox', 'vendor_adjusted', '2026-12-28T18:00:00+05:30')"
        )
        conn.execute("INSERT INTO price_bar VALUES (1, '2026-12-28', 1, 2, 0.5, 1.5, 100)")
    conn.close()
    return db


def _reads(db, *queries):
    conn = open_read(db)
    try:
        return [conn.execute(query).fetchone()[0] for query in queries]
    finally:
        conn.close()


def _wait_until_loading(db):
    """Until the load's transaction is open: no one else can start to write."""
    conn = sqlite3.connect(db, timeout=0, isolation_level=None)
    try:
        for _ in range(3000):
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                return
            conn.execute("ROLLBACK")
            time.sleep(0.01)
    finally:
        conn.close()
    raise AssertionError("the load never began")


def test_a_newer_seed_reaches_a_store_that_is_already_there(older):
    """Killed half-way it changes nothing; a second start during the load is harmless."""
    killed = start(older)
    _wait_until_loading(older)
    assert killed.call("/companies?q=HONASA")[1]["error"] == "store_preparing"
    killed.proc.kill()
    killed.proc.wait()
    assert _reads(older, HONASA_MONTHS, "SELECT count(*) FROM price_bar") == [3, 1]

    first = start(older)
    _wait_until_loading(older)
    second = start(older)
    try:
        assert first.wait_store()["seed_version"] == SEED_DIR.name
        store = second.wait_store()
        assert store["seed_version"] in ("2026-12-v1", SEED_DIR.name)
        assert store["reason"] is None or "locked" in store["reason"]
        for sidecar in (first, second):
            assert sidecar.call("/companies?q=HONASA")[0] == 200
    finally:
        assert (first.stop(), second.stop()) == (0, 0)
    assert _reads(
        older, HONASA_MONTHS, "SELECT count(*) FROM price_bar",
        "SELECT value FROM schema_meta WHERE key = 'seed_version'", "PRAGMA quick_check",
    ) == [6, 1, SEED_DIR.name, "ok"]


def test_a_newer_seed_that_cannot_be_loaded_leaves_the_store_ready_on_its_own(older, tmp_path):
    pack = tmp_path / "2026-12-v2"
    pack.mkdir()
    (pack / "MANIFEST.json").write_text('{"seed_version": "2026-12-v2"}')
    state = StoreState(db=older, seed=pack)
    prepare(state)
    said = state.as_dict()
    assert (said["state"], said["seed_version"]) == ("ready", "2026-12-v1")
    assert "2026-12-v2 was not loaded, and the store stays on 2026-12-v1: PackError" in said["reason"]


def test_a_missing_seed_is_a_failed_store_in_words(tmp_path):
    sidecar = start(tmp_path / "tipcheck.sqlite", seed=tmp_path / "no-such-pack")
    try:
        store = sidecar.wait_store("failed", timeout=30)
        assert "no-such-pack" in store["reason"]
        status, body = sidecar.call("/companies?q=NAZARA")
        assert status == 503
        assert body["error"] == "store_failed"
        assert "no-such-pack" in body["reason"]
    finally:
        sidecar.stop()
    assert not (tmp_path / "tipcheck.sqlite").exists()


def test_reads_wait_while_the_store_is_prepared(tmp_path):
    sidecar = start(tmp_path / "tipcheck.sqlite")
    try:
        status, body = sidecar.call("/companies?q=NAZARA")
        # The seed load takes seconds, so the first read lands before it is done.
        assert (status, body["error"]) == (503, "store_preparing")
    finally:
        sidecar.stop()


def test_the_routes_read_through_a_connection_that_cannot_write(seeded):
    conn = open_read(seeded.db)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM check_run")
    finally:
        conn.close()


def test_prepare_never_raises(tmp_path):
    state = StoreState(db=tmp_path / "tipcheck.sqlite", seed=tmp_path / "absent")
    prepare(state)
    assert state.as_dict()["state"] == "failed"


# --- the read queries ----------------------------------------------------------------


def test_pick_a_company_by_an_old_symbol_or_either_isin(seeded):
    pvr = company_id(seeded, "PVR")
    assert pvr == company_id(seeded, "PVRINOX")
    nazara = company_id(seeded, "NAZARA")
    assert company_id(seeded, "INE418L01021") == company_id(seeded, "INE418L01047") == nazara
    status, body = seeded.call("/companies?q=%20")
    assert (status, body["error"]) == (400, "bad_request")


def test_the_report_carries_the_eight_cards_in_order(seeded):
    status, body = seeded.call(f"/companies/{company_id(seeded, 'NAZARA')}/report")
    assert status == 200
    assert body["cards"] == [
        "results_quality", "price_reaction", "shareholding", "breakouts",
        "vs_market", "valuation", "balance_sheet", "risks_news",
    ]
    report = body["report"]
    assert report["company"]["display_name"] == "NAZARA"
    assert report["price_reaction"]["tally"]["counts"] == {"followed": 1, "ignored": 5, "opposed": 2}
    assert report["price_reaction"]["tally"]["total"] == 8
    windows = report["vs_market"]["windows"]
    assert (windows["21"]["counts"]["beat"], windows["21"]["total"]) == (3, 6)
    assert (windows["63"]["counts"]["beat"], windows["63"]["total"]) == (4, 6)
    assert round(report["shareholding"]["pledged_pct_of_promoter"], 1) == 87.7
    pe = report["valuation"]["latest"]["measures"]["pe"]
    assert (round(pe["value"], 1), pe["status"]) == (1175.6, "ok")
    for card in body["cards"]:
        run = body["latest_runs"].get(card)
        assert run is None or run["check_id"] == card


def test_one_card(seeded):
    pvr = company_id(seeded, "PVRINOX")
    status, body = seeded.call(f"/companies/{pvr}/cards/price_reaction")
    assert status == 200
    assert body["card"] == "price_reaction"
    assert body["data"]["tally"]["counts"] == {
        "followed": 4, "ignored": 2, "opposed": 1, "not judged": 1,
    }
    assert seeded.call(f"/companies/{pvr}/cards/no_such_card")[1]["error"] == "no_such_card"


def test_latest_run_and_history(seeded):
    nazara = company_id(seeded, "NAZARA")
    status, body = seeded.call(f"/companies/{nazara}/latest-runs")
    assert status == 200
    latest = body["latest_runs"]["price_reaction"]
    assert latest["origin"] == "study_import" and latest["status"] == "done"

    status, body = seeded.call(f"/companies/{nazara}/history/price_reaction")
    assert status == 200
    runs = body["runs"]
    assert [r["run"]["run_id"] for r in runs] == sorted((r["run"]["run_id"] for r in runs), reverse=True)
    assert runs[0]["run"]["run_id"] == latest["run_id"]
    assert len(runs[0]["changed"]) == latest["n_added"]
    # A gap is a status with its reason in words, never a zero.
    gaps = [c for c in runs[0]["changed"] if c["status"] != "ok"]
    assert gaps and all(c["reason"] for c in gaps)


def test_unknown_things_are_404_and_bad_ids_400(seeded):
    assert seeded.call("/companies/999999999/report")[1]["error"] == "no_such_company"
    assert seeded.call("/companies/abc/report")[0] == 404
    assert seeded.call("/companies/1/history/DROP%20TABLE")[0] == 400


# --- shutdown -----------------------------------------------------------------------


def test_shutdown_with_the_token_stops_the_process(seeded):
    # Started the way the app starts it: watching stdin, so a thread is parked reading it when the
    # interpreter exits - which must still be a clean exit 0, not an abort.
    again = start(seeded.db, extra=("--watch-stdin",))
    again.wait_store(timeout=30)
    status, body = again.call("/shutdown", method="POST")
    assert (status, body) == (200, {"status": "shutting_down"})
    assert again.proc.wait(timeout=10) == 0


def test_a_closed_stdin_stops_a_watching_sidecar(seeded):
    again = start(seeded.db, extra=("--watch-stdin",))
    again.proc.stdin.close()
    assert again.proc.wait(timeout=10) == 0
