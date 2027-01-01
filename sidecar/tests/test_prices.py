"""The price refresh routes, in this process, with Upstox mocked: loopback is the only network."""

from __future__ import annotations

import functools
import http.client
import json
import re
import threading
from datetime import datetime

import pytest

import sidecartest  # noqa: F401 - puts the sidecar and its libraries on the path
import upstoxday
from tipcheckstore import connect
from tipchecksidecar.server import Sidecar
from tipchecksidecar.store import PREPARING, READY, StoreState

SIDECAR_TOKEN = "s" * 40
UPSTOX_TOKEN = "FAKE-TOKEN.do-not-leak.0123456789"
COMPANY, NO_ISIN = "/companies/1/prices/refresh", "/companies/2/prices/refresh"
DAYS = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]


class Upstox:
    """Made-up candles in the documented shape; `step` is given instead when it is set."""

    def __init__(self):
        self.days = list(DAYS)
        self.step = None
        self.asked = []
        self.hold = None  # an event the answer waits for
        self.entered = threading.Event()

    def __call__(self, url, headers):
        self.asked.append((url, headers["Authorization"]))
        self.entered.set()
        if self.hold is not None:
            assert self.hold.wait(10)
        if isinstance(self.step, Exception):
            raise self.step
        if self.step is not None:
            return self.step
        last, first = re.search(r"/days/1/([\d-]+)/([\d-]+)$", url).groups()
        candles = [[f"{day}T00:00:00+05:30", 99, 102, 98, 100, 1000, 0]
                   for day in reversed(self.days) if first <= day <= last]
        return upstoxday.Reply(200, json.dumps(
            {"status": "success", "data": {"candles": candles}}).encode())


class Served:
    def __init__(self, folder):
        self.folder, self.db = folder, folder / "tipcheck.sqlite"
        conn = connect(self.db)
        with conn:
            conn.executemany("INSERT INTO company (company_id, display_name, created_at)"
                             " VALUES (?, ?, '2026-12-01T00:00:00+05:30')", [(1, "MADEUP"), (2, "NOISIN")])
            conn.executemany("INSERT INTO company_alias (company_id, kind, value, valid_from, valid_to)"
                             " VALUES (?, 'isin', ?, '2020-01-01', ?)",
                             [(1, "INE000A01019", "2026-12-01"), (1, "INE000A01001", None),
                              (2, "INE000B01009", "2026-12-01")])
        self.conn = conn
        self.upstox = Upstox()
        self.at = "2026-12-24T21:00:00+05:30"
        self.log, self.answers = [], []
        self.state = StoreState(db=self.db, seed=folder / "no-seed", state=READY)
        self.server = Sidecar(
            ("127.0.0.1", 0), SIDECAR_TOKEN, self.state, log=self.log.append,
            refresh=functools.partial(
                upstoxday.refresh, fetch=self.upstox, pacer=upstoxday.Pacer(0.0),
                now=lambda: datetime.fromisoformat(self.at)))
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()

    def call(self, path, method="POST", token=UPSTOX_TOKEN):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=15)
        headers = {"X-Sidecar-Token": SIDECAR_TOKEN}
        if token is not None:
            headers["X-Upstox-Token"] = token
        try:
            conn.request(method, path, headers=headers)
            answer = conn.getresponse()
            text = answer.read().decode()
            self.answers.append(f"{answer.getheaders()} {text}")
            return answer.status, json.loads(text)
        finally:
            conn.close()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        self.conn.close()


@pytest.fixture
def served(tmp_path):
    served = Served(tmp_path)
    yield served
    served.close()


def test_a_company_is_pulled_then_has_nothing_new_then_is_topped_up(served):
    status, body = served.call(COMPANY)
    assert status == 200
    assert (body["what"], body["instrument_key"]) == ("first_pull", "NSE_EQ|INE000A01001")
    assert (body["first_date"], body["last_date"], body["bars"]) == (DAYS[0], DAYS[-1], 4)
    assert served.call(COMPANY)[1]["what"] == "nothing_new"
    served.upstox.days.append("2026-12-28")
    served.at = "2026-12-28T21:00:00+05:30"
    body = served.call(COMPANY)[1]
    assert (body["what"], body["bars_added"], body["added_to"]) == ("topped_up", 1, "2026-12-28")


@pytest.mark.parametrize("name,key", [
    ("niftybees", "NSE_EQ|INF204KB14I2"), ("nifty-50", "NSE_INDEX|Nifty 50"),
    ("nifty-it", "NSE_INDEX|Nifty IT"), ("nifty-oil-and-gas", "NSE_INDEX|NIFTY OIL AND GAS")])
def test_the_benchmarks_have_the_same_route(served, name, key):
    status, body = served.call(f"/benchmarks/{name}/prices/refresh")
    assert (status, body["instrument_key"], body["bars"]) == (200, key, 4)


@pytest.mark.parametrize("path,method,token,status,error", [
    (COMPANY, "GET", UPSTOX_TOKEN, 405, "method_not_allowed"),
    (COMPANY, "POST", None, 400, "upstox_token_required"),
    (COMPANY, "POST", "two words", 400, "upstox_token_required"),
    (NO_ISIN, "POST", UPSTOX_TOKEN, 409, "no_current_isin"),
    ("/companies/99/prices/refresh", "POST", UPSTOX_TOKEN, 404, "no_such_company"),
    ("/benchmarks/sensex/prices/refresh", "POST", UPSTOX_TOKEN, 404, "no_such_benchmark"),
])
def test_what_is_refused_before_upstox_is_asked(served, path, method, token, status, error):
    assert (served.call(path, method, token)[0], json.loads(served.answers[-1].split("] ", 1)[1])["error"]) == (
        status, error)
    assert served.upstox.asked == []


def test_a_store_still_being_prepared_is_not_refreshed(served):
    served.state.state = PREPARING
    assert served.call("/benchmarks/nifty-50/prices/refresh")[1]["error"] == "store_preparing"
    assert served.upstox.asked == []


def test_other_routes_answer_while_a_refresh_waits_and_a_second_one_is_turned_away(served):
    served.upstox.hold = threading.Event()
    done = []
    first = threading.Thread(target=lambda: done.append(served.call(COMPANY)))
    first.start()
    try:
        assert served.upstox.entered.wait(10)
        assert served.call("/companies/1", "GET", None)[0] == 200
        assert served.call("/companies/1/report", "GET", None)[0] == 200
        assert (served.call(COMPANY)[0], len(served.upstox.asked)) == (409, 1)
    finally:
        served.upstox.hold.set()
        first.join(10)
    assert done[0][1]["what"] == "first_pull"
    assert served.conn.execute("SELECT count(*) FROM price_series").fetchone()[0] == 1


def test_the_upstox_token_is_nowhere_afterwards(served, capfd):
    """Success and every kind of failure, then a search of all that was said and all that was kept."""
    words = f"Invalid header value b'Bearer {UPSTOX_TOKEN}'"
    quoted = json.dumps({"status": "error", "errors": [
        {"error_code": "UDAPI100050", "message": UPSTOX_TOKEN, "invalid_value": UPSTOX_TOKEN}]}).encode()
    assert served.call(COMPANY)[0] == 200
    assert served.upstox.asked[0][1] == f"Bearer {UPSTOX_TOKEN}"
    assert all(UPSTOX_TOKEN not in url for url, _ in served.upstox.asked)

    served.at = "2026-12-28T21:00:00+05:30"
    for step, error in [
        (upstoxday.Reply(401, quoted), "prices_token_refused"),
        (upstoxday.Reply(429, quoted), "prices_rate_limited"),
        (upstoxday.Reply(503, quoted), "prices_unavailable"),
        (upstoxday.Reply(302, quoted), "prices_refused"),
        (upstoxday.Reply(200, quoted), "prices_malformed"),
        (upstoxday.Reply(200, b"not json"), "prices_malformed"),
        (TimeoutError(words), "prices_unavailable"),
        (ValueError(words), "prices_unavailable"),
    ]:
        served.upstox.step = step
        status, body = served.call(COMPANY)
        assert (status, body["error"]) == (502, error)

    def broken(db, data_dir, key, token):
        raise RuntimeError(f"a bug quoting {token}")

    served.server.refresh = broken
    status, body = served.call(COMPANY)
    assert (status, body["reason"]) == (500, "the refresh failed: RuntimeError")

    printed = capfd.readouterr()
    said = "\n".join([*served.log, *served.answers, printed.out, printed.err])
    assert COMPANY in said and "do-not-leak" not in said
    kept = [path for path in served.folder.rglob("*") if path.is_file()]
    assert {"tipcheck.sqlite", "tipcheck.sqlite-wal"} <= {path.name for path in kept}
    assert any(path.suffix == ".gz" for path in kept)
    for path in kept:
        data = path.read_bytes()
        if path.suffix == ".gz":
            data = upstoxday.raw.gzip.decompress(data)
        assert b"do-not-leak" not in data, path


def test_what_is_held_is_read_without_the_upstox_token_and_follows_each_refresh(served):
    def prices(company=1):
        status, body = served.call(f"/companies/{company}/held", "GET", None)
        assert status == 200
        return body["prices"]

    assert (prices()["count"], prices()["last_try"]) == (0, None)
    assert served.call(COMPANY)[0] == 200
    held = prices()
    assert (held["instrument_key"], held["count"], held["first"], held["last"]) == (
        "NSE_EQ|INE000A01001", 4, DAYS[0], DAYS[-1])
    assert (held["fetched_at"], held["last_try"]["outcome"]) == (served.at, "content")

    # No answer at all is recorded under the address asked, an answer under the file it is kept in.
    for at, step, outcome, said in [
        ("2026-12-28T21:00:00+05:30", TimeoutError("late"), "failed", "Upstox did not answer in time"),
        ("2026-12-28T21:05:00+05:30", upstoxday.Reply(200, b"not json"), "failed", "Upstox's answer is not JSON"),
        ("2026-12-28T21:10:00+05:30", upstoxday.Reply(401, b"{}"), "refused", "Upstox refused the sign-in (HTTP 401)"),
    ]:
        served.at, served.upstox.step = at, step
        assert served.call(COMPANY)[0] == 502
        held = prices()
        assert (held["last_try"]["fetched_at"], held["last_try"]["outcome"]) == (at, outcome)
        assert held["last_try"]["detail"].startswith(said)
        assert (held["count"], held["last"]) == (4, DAYS[-1])

    assert (prices(2)["instrument_key"], prices(2)["count"]) == (None, 0)
    assert served.call("/companies/99/held", "GET", None)[0] == 404
    assert served.call("/companies/1/held", "POST", None)[0] == 405


def test_the_benchmarks_held_are_in_every_companys_answer(served):
    assert served.call("/benchmarks/nifty-50/prices/refresh")[0] == 200
    held = served.call("/companies/1/held", "GET", None)[1]["benchmarks"]
    assert (held["nifty-50"]["count"], held["niftybees"]["count"]) == (4, 0)


def test_a_companys_own_sector_index_is_held_beside_them_and_no_other(served):
    with served.conn:
        served.conn.execute("UPDATE company SET sector = 'Information Technology' WHERE company_id = 1")
    assert served.call("/benchmarks/nifty-it/prices/refresh")[0] == 200
    held = {cid: served.call(f"/companies/{cid}/held", "GET", None)[1]["benchmarks"] for cid in (1, 2)}
    assert held[1]["nifty-it"]["count"] == 4 and set(held[1]) == {"niftybees", "nifty-50", "nifty-it"}
    assert set(held[2]) == {"niftybees", "nifty-50"}


def test_what_a_pull_brings_with_the_company_is_named_in_order(served):
    with served.conn:
        served.conn.execute("UPDATE company SET sector = 'Information Technology' WHERE company_id = 1")
        served.conn.execute("UPDATE company SET sector = 'Capital Goods' WHERE company_id = 2")
    one, two = (served.call(f"/companies/{cid}/held", "GET", None)[1] for cid in (1, 2))
    nifty = {"route": "niftybees", "name": "NIFTYBEES (the Nifty 50 fund)"}
    assert (one["pulls"], one["no_sector_index"]) == ([nifty, {"route": "nifty-it", "name": "Nifty IT"}], None)
    assert (two["pulls"], two["no_sector_index"]) == ([nifty], "no NSE index of its whole sector, Capital Goods, is followed here")


def test_a_benchmark_already_complete_is_not_asked_for_again(served):
    assert served.call("/benchmarks/niftybees/prices/refresh")[1]["requests"] == 2
    asked = len(served.upstox.asked)
    body = served.call("/benchmarks/niftybees/prices/refresh")[1]
    assert (body["what"], body["requests"], len(served.upstox.asked)) == ("nothing_new", 0, asked)
