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

import pytest

from sidecartest import ENTRY, SEED_DIR, start
from tipchecksidecar.store import StoreState, open_read, prepare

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
