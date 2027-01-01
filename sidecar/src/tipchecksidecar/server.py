"""The sidecar's HTTP contract: loopback only, a per-launch token, the store's read queries, and the
routes that refresh day prices from Upstox.

Every request but `GET /health` must carry `X-Sidecar-Token`, compared with `hmac.compare_digest`;
without it the answer is 401 and nothing is read. There are no CORS headers, so a web page that
guesses the port can neither pass the check nor read an answer.

    GET  /health                                  open: alive, and where the store is
    POST /shutdown                                stop serving and exit
    GET  /companies?q=<text>                      "pick a company": symbol, ISIN or name prefix
    GET  /companies/<id>                          one company and its dated aliases
    GET  /companies/<id>/report                   the eight cards, in order, with their latest runs
    GET  /companies/<id>/cards/<card>             one card
    GET  /companies/<id>/held                     what the store holds, a kind of data at a time
    GET  /companies/<id>/latest-runs              every check's latest run
    GET  /companies/<id>/history/<check>          a check's run log, newest first
    POST /companies/<id>/prices/refresh           bring the company's Upstox day bars up to date
    POST /benchmarks/<name>/prices/refresh        the same for the Nifty or a sector index, by its name
    POST /companies/<id>/checks/run               run the checks for the company, on a thread
    GET  /companies/<id>/checks                   the checks, how far the company's run got, the latest runs

The two refresh routes and the checks' run are the only ones that write to the store or reach the
network: the refresh asks Upstox and writes prices; the run asks NSE's archive, through nsefilings,
and writes answers through the libraries' save routine (`checks.py`). The refresh routes also
need `X-Upstox-Token`, Upstox's access token for that one call: it is taken off the request, handed
to `upstoxday.refresh` and dropped. It is never logged, stored or put in an answer, and an
unexpected error on these routes is answered by its type alone, never its text.

Answers are JSON. A store that is still being built from the seed answers 503 `store_preparing`;
one that failed answers 503 `store_failed` with the reason in words.
"""

from __future__ import annotations

import dataclasses
import hmac
import json
import re
import sqlite3
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import upstoxday
from tipcheckstore import read

from .checks import CheckRuns, ChecksBusy
from .store import FAILED, READY, StoreState, open_read

TOKEN_HEADER = "X-Sidecar-Token"
UPSTOX_TOKEN_HEADER = "X-Upstox-Token"
SEARCH_LIMIT = 50
MAX_QUERY = 64

_COMPANY = re.compile(r"^/companies/(\d{1,9})(/.*)?$")
_REFRESH = re.compile(r"^/(?:companies/(\d{1,9})|benchmarks/([a-z0-9-]{1,32}))/prices/refresh$")
_CHECKS = re.compile(r"^/companies/(\d{1,9})/checks(/run)?$")
_CHECK_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class HttpError(Exception):
    def __init__(self, status: HTTPStatus, error: str, reason: str | None = None) -> None:
        super().__init__(error)
        self.status = status
        self.error = error
        self.reason = reason


def jsonable(value: Any) -> Any:
    """Rows, tallies and nested dicts as plain JSON values."""
    if isinstance(value, sqlite3.Row):
        return {key: jsonable(value[key]) for key in value.keys()}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return jsonable(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


class Sidecar(ThreadingHTTPServer):
    """The server, with the token and the store state the handler reads."""

    daemon_threads = True

    def __init__(self, address: tuple[str, int], token: str, store: StoreState, log=None,
                 refresh: Callable[..., upstoxday.Outcome] = upstoxday.refresh,
                 checks: CheckRuns | None = None) -> None:
        super().__init__(address, Handler)
        self.refresh = refresh  # replaced in tests, which never reach Upstox
        self.checks = checks or CheckRuns(store.db)  # tests hand in one with a stand-in for NSE
        self.token = token
        self.store = store
        self.log = log or (lambda line: print(line, file=sys.stderr, flush=True))

    def stop_soon(self) -> None:
        """Stop serving from outside the request thread, so the reply still goes out."""
        threading.Thread(target=self.shutdown, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server: Sidecar
    protocol_version = "HTTP/1.1"
    server_version = "tipcheck-sidecar"
    sys_version = ""

    def do_GET(self) -> None:  # noqa: N802 - the stdlib's spelling
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle("DELETE")

    def _handle(self, method: str) -> None:
        started = time.monotonic()
        split = urlsplit(self.path)
        status = HTTPStatus.INTERNAL_SERVER_ERROR
        after: Callable[[], None] | None = None
        try:
            if split.path != "/health" and not self._authorised():
                raise HttpError(HTTPStatus.UNAUTHORIZED, "unauthorized")
            status, body, after = self._route(method, split.path, parse_qs(split.query))
        except HttpError as err:
            status = err.status
            body = {"error": err.error, "reason": err.reason}
        except Exception as exc:  # noqa: BLE001 - a bug answers 500 in words, never a hang
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            body = {"error": "internal", "reason": f"{type(exc).__name__}: {exc}"}
        self._send(status, body)
        ms = (time.monotonic() - started) * 1000
        self.server.log(f"{method} {split.path} {int(status)} {ms:.0f}ms")
        if after is not None:
            after()

    def _authorised(self) -> bool:
        provided = self.headers.get(TOKEN_HEADER, "")
        return hmac.compare_digest(provided.encode(), self.server.token.encode())

    def _route(self, method: str, path: str, query: dict[str, list[str]]):
        if path == "/health":
            _only(method, "GET")
            return HTTPStatus.OK, {"status": "ok", "store": self.server.store.as_dict()}, None
        if path == "/shutdown":
            _only(method, "POST")
            return HTTPStatus.OK, {"status": "shutting_down"}, self.server.stop_soon
        match = _REFRESH.match(path)
        if match:
            _only(method, "POST")
            return HTTPStatus.OK, self._refresh_prices(match.group(1), match.group(2)), None
        match = _CHECKS.match(path)
        if match:
            company_id = int(match.group(1))
            if match.group(2):
                _only(method, "POST")
                return HTTPStatus.OK, self._run_checks(company_id), None
            _only(method, "GET")
            return HTTPStatus.OK, self._read(lambda conn: self._checks(conn, company_id)), None
        _only(method, "GET")
        if path == "/companies":
            text = (query.get("q") or [""])[0].strip()
            if not text:
                raise HttpError(HTTPStatus.BAD_REQUEST, "bad_request", "q is required")
            if len(text) > MAX_QUERY:
                raise HttpError(HTTPStatus.BAD_REQUEST, "bad_request", "q is too long")
            return HTTPStatus.OK, self._read(lambda conn: _search(conn, text)), None
        match = _COMPANY.match(path)
        if match:
            company_id, rest = int(match.group(1)), match.group(2) or ""
            return HTTPStatus.OK, self._read(lambda conn: _company_route(conn, company_id, rest)), None
        raise HttpError(HTTPStatus.NOT_FOUND, "not_found")

    def _refresh_prices(self, company_id: str | None, benchmark: str | None) -> dict:
        token = self.headers.get(UPSTOX_TOKEN_HEADER, "").strip()
        del self.headers[UPSTOX_TOKEN_HEADER]  # the handler outlives this call on a kept connection
        if not upstoxday.token_is_usable(token):
            raise HttpError(HTTPStatus.BAD_REQUEST, "upstox_token_required",
                            f"{UPSTOX_TOKEN_HEADER} must carry the Upstox access token")
        if benchmark is not None:
            key = upstoxday.BENCHMARKS.get(benchmark)
            if key is None:
                raise HttpError(HTTPStatus.NOT_FOUND, "no_such_benchmark")
            self._ready_store()
        else:
            key = self._read(lambda conn: _company_instrument(conn, int(company_id)))
        db = self.server.store.db
        error = None
        try:
            return dataclasses.asdict(self.server.refresh(db, db.parent, key, token))
        except upstoxday.RefreshRunning as exc:
            error = HttpError(HTTPStatus.CONFLICT, "refresh_running", str(exc))
        except upstoxday.RefreshFailed as exc:
            error = HttpError(HTTPStatus.BAD_GATEWAY, f"prices_{exc.kind}", exc.words)
        except Exception as exc:  # noqa: BLE001 - its text is not ours, so only its type is told
            error = HttpError(HTTPStatus.INTERNAL_SERVER_ERROR, "internal",
                              f"the refresh failed: {type(exc).__name__}")
        raise error

    def _run_checks(self, company_id: int) -> dict:
        self._read(lambda conn: _company(conn, company_id))
        try:
            return {"progress": self.server.checks.start(company_id)}
        except ChecksBusy as exc:
            raise HttpError(HTTPStatus.CONFLICT, "checks_running",
                            f"the checks are already running, for company {exc}") from None

    def _checks(self, conn: sqlite3.Connection, company_id: int) -> dict:
        _company(conn, company_id)
        return {
            "cards": list(read.CARDS),
            "registered": self.server.checks.registered(),
            "progress": self.server.checks.progress(company_id),
            "latest_runs": read.latest_runs(conn, company_id),
        }

    def _ready_store(self) -> StoreState:
        store = self.server.store
        state = store.as_dict()
        if state["state"] == FAILED:
            raise HttpError(HTTPStatus.SERVICE_UNAVAILABLE, "store_failed", state["reason"])
        if state["state"] != READY:
            raise HttpError(HTTPStatus.SERVICE_UNAVAILABLE, "store_preparing")
        return store

    def _read(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        conn = open_read(self._ready_store().db)
        try:
            return jsonable(fn(conn))
        finally:
            conn.close()

    def _send(self, status: HTTPStatus, body: Any) -> None:
        data = json.dumps(body, allow_nan=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        # The default line carries the request line only, but `_handle` writes a shorter one of its
        # own; this keeps the stdlib's from doubling it.
        return


def _only(method: str, allowed: str) -> None:
    if method != allowed:
        raise HttpError(HTTPStatus.METHOD_NOT_ALLOWED, "method_not_allowed")


def _search(conn: sqlite3.Connection, text: str) -> dict:
    rows = read.find_company(conn, text)
    return {"query": text, "companies": rows[:SEARCH_LIMIT], "more": len(rows) > SEARCH_LIMIT}


def _company(conn: sqlite3.Connection, company_id: int) -> sqlite3.Row:
    company = conn.execute("SELECT * FROM company WHERE company_id = ?", (company_id,)).fetchone()
    if company is None:
        raise HttpError(HTTPStatus.NOT_FOUND, "no_such_company")
    return company


def _company_instrument(conn: sqlite3.Connection, company_id: int) -> str:
    _company(conn, company_id)
    key = upstoxday.company_instrument(conn, company_id)
    if key is None:
        raise HttpError(HTTPStatus.CONFLICT, "no_current_isin",
                        "the store has no current ISIN for this company, so Upstox cannot be asked")
    return key


def _benchmarks(conn: sqlite3.Connection, company_id: int) -> dict[str, str]:
    """The Nifty, and the index of this company's own sector when it has one."""
    _, index = upstoxday.company_sector(conn, company_id)
    routes = ("niftybees", "nifty-50", *((index.route,) if index else ()))
    return {route: upstoxday.BENCHMARKS[route] for route in routes}


def _pulled_with_it(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """What a pull of this company's prices brings after them, in order, each by its refresh route's
    name; and why there is no sector index among them, when there is none."""
    sector, index = upstoxday.company_sector(conn, company_id)
    pulls = [{"route": "niftybees", "name": upstoxday.NIFTYBEES_NAME}]
    if index is not None:
        pulls.append({"route": index.route, "name": index.name})
    return {"pulls": pulls, "no_sector_index": None if index else upstoxday.no_sector_index(sector)}


def _company_route(conn: sqlite3.Connection, company_id: int, rest: str) -> Any:
    company = _company(conn, company_id)
    if rest in ("", "/"):
        return {"company": company, "aliases": read.company_aliases(conn, company_id)}
    if rest == "/report":
        return {
            "company": company,
            "aliases": read.company_aliases(conn, company_id),
            "cards": list(read.CARDS),
            "report": read.report(conn, company_id),
            "latest_runs": read.latest_runs(conn, company_id),
        }
    if rest == "/held":
        key = upstoxday.company_instrument(conn, company_id)
        return {
            **read.held(
                conn, company_id, instrument_key=key,
                price_locators=upstoxday.source_locators(key) if key else (),
                benchmarks=_benchmarks(conn, company_id)),
            **_pulled_with_it(conn, company_id),
        }
    if rest == "/latest-runs":
        return {"latest_runs": read.latest_runs(conn, company_id)}
    parts = rest.strip("/").split("/")
    if len(parts) == 2 and parts[0] == "cards":
        card = parts[1]
        if card not in read.CARDS:
            raise HttpError(HTTPStatus.NOT_FOUND, "no_such_card")
        return {"card": card, "data": getattr(read, f"card_{card}")(conn, company_id)}
    if len(parts) == 2 and parts[0] == "history":
        check = parts[1]
        if not _CHECK_ID.match(check):
            raise HttpError(HTTPStatus.BAD_REQUEST, "bad_request", "not a check id")
        return {"check_id": check, "runs": read.history(conn, company_id, check)}
    raise HttpError(HTTPStatus.NOT_FOUND, "not_found")
