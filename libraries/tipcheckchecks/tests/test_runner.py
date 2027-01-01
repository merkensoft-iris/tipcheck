"""The runner: one `check_run` per check whatever the check does, progress another thread can read,
and checks found by their module rather than listed here."""

from __future__ import annotations

import json
import threading

from checkstest import NOW, company, needs_seed
from checkstest import data_dir, no_network, seeded_template, store  # noqa: F401  (pytest fixtures)
from tipcheckchecks import Finished, plan, registered, run_checks
from tipcheckstore import connect, read

pytestmark = needs_seed


class Fake:
    """A check with the shape the runner takes; `act` is what its run does."""

    check_id = "results_quality"
    version = "test/1"
    title = "A stand-in"
    card_order = 1
    params = json.dumps({"test": True})

    def __init__(self, act):
        self.act = act

    def run(self, ctx):
        return self.act(ctx)


def _run(store, data_dir, check, symbol="NAZARA"):
    return run_checks(store, company(store, symbol), data_dir, checks=[check], now=lambda: NOW)


def test_the_registered_checks_are_found_by_their_module_in_card_order():
    checks = registered()
    assert list(checks) == ["results_quality"]
    assert checks["results_quality"].card_order == 1 and checks["results_quality"].version == "1.0.0"


def test_a_check_that_could_not_run_gets_a_run_of_its_own_in_words(store, data_dir):
    progress = _run(store, data_dir, Fake(lambda ctx: Finished("cant_run", "Nothing to read.", "no filing")))
    run = read.latest_run(store, company(store, "NAZARA"), "results_quality")
    assert (run["version"], run["origin"], run["status"], run["reason"]) == ("test/1", "app", "cant_run", "no filing")
    step = progress.snapshot()["steps"][0]
    assert (step["state"], step["said"], step["run_id"]) == ("cant_run", "Nothing to read.", run["run_id"])


def test_a_check_that_raises_is_a_failed_run_with_the_error(store, data_dir):
    def boom(ctx):
        raise RuntimeError("the file is not XBRL")

    progress = _run(store, data_dir, Fake(boom))
    run = read.latest_run(store, company(store, "NAZARA"), "results_quality")
    assert (run["status"], run["reason"]) == ("failed", "RuntimeError: the file is not XBRL")
    assert progress.snapshot()["steps"][0]["state"] == "failed"
    assert progress.snapshot()["running"] is False


def test_a_done_run_that_wrote_nothing_adds_no_run_and_moves_last_checked(store, data_dir):
    nazara = company(store, "NAZARA")
    before = read.latest_run(store, nazara, "results_quality")
    _run(store, data_dir, Fake(lambda ctx: Finished("done", "Nothing new.")))
    after = read.latest_run(store, nazara, "results_quality")
    assert after["run_id"] == before["run_id"] and after["last_checked_at"] == NOW


def test_an_unknown_status_is_a_failed_run(store, data_dir):
    _run(store, data_dir, Fake(lambda ctx: Finished("great", "!")))
    run = read.latest_run(store, company(store, "NAZARA"), "results_quality")
    assert run["status"] == "failed" and "unknown status" in run["reason"]


def test_the_checks_version_is_defined_before_it_runs(store, data_dir):
    seen = []
    _run(store, data_dir, Fake(lambda ctx: seen.append(ctx.conn.execute(
        "SELECT title FROM check_def WHERE check_id = 'results_quality' AND version = 'test/1'").fetchone()[0])
        or Finished("done", "")))
    assert seen == ["A stand-in"]


def test_progress_is_read_from_another_thread_while_a_check_runs(store, data_dir):
    entered, release = threading.Event(), threading.Event()

    def slow(ctx):
        ctx.say("reading the filings")
        entered.set()
        assert release.wait(10)
        return Finished("cant_run", "Stopped.", "test")

    nazara = company(store, "NAZARA")
    progress = plan(nazara, [Fake(slow)], NOW)
    db = store.execute("PRAGMA database_list").fetchone()["file"]

    def work():  # the run's own connection, on its own thread, as the sidecar runs it
        run_checks(connect(db), nazara, data_dir, checks=[Fake(slow)], progress=progress, now=lambda: NOW)

    worker = threading.Thread(target=work)
    snapshot = progress.snapshot()
    assert snapshot["running"] and snapshot["steps"][0]["state"] == "waiting"
    worker.start()
    assert entered.wait(10)
    snapshot = progress.snapshot()
    assert snapshot["steps"][0]["state"] == "running" and snapshot["steps"][0]["doing"] == "reading the filings"
    release.set()
    worker.join(10)
    assert progress.snapshot()["steps"][0]["state"] == "cant_run" and not progress.snapshot()["running"]
