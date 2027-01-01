"""The real sidecar over a fake Upstox and a stand-in for NSE: a test-only entry, started in place of
bin/tipcheck-sidecar.

It is a file of the tests and of nothing else: the shipped sidecar has no switch, variable or address
that leads here. A live call is impossible in this process, not merely avoided: before anything else
runs, an audit hook (which Python cannot remove again) refuses to look up or connect to any address
but 127.0.0.1, and the library's own fetch is replaced by one that raises.

FAKE_UPSTOX_DIR holds what the tests steer it with, read again for every request:

  plan.json     {"at": the clock, "last": the last session served,
                 "status": an HTTP status other than 200, "raise": "timeout",
                 "scale": every price times this, "first": the first session served,
                 "print_token": print the token to stderr, in two writes}
  hold          while this file exists, an answer waits
  asked.jsonl   written here: each request's address, and whether it carried the expected token
                (its sha256 is in the plan; the token itself is never written down)

With FAKE_UPSTOX_MADE_UP set, a store that is not there is made up, small, instead of built from the
seed: four companies nobody has heard of.

The checks' fetch asks a stand-in for nsefilings that serves the fixture filings (step 5's results
files in libraries/tipcheckxbrl/tests/fixtures, step 6's shareholding files in
libraries/tipcheckrecompute/tests/fixtures) and fails every other file, on a clock set to a weekday
evening so the host's quiet hours never stop it. FAKE_UPSTOX_DIR/nse-asked.txt lists what it was
asked for.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

LOOPBACK = {"127.0.0.1", None, ""}


def _loopback_only(event: str, args: tuple) -> None:
    if event == "socket.connect":
        address = args[1]
        if not (isinstance(address, tuple) and address[0] in LOOPBACK):
            raise RuntimeError("a test tried to leave this computer")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        if args[0] not in LOOPBACK:
            raise RuntimeError("a test tried to look up another computer")


sys.addaudithook(_loopback_only)

ROOT = Path(__file__).resolve().parents[4]
for source in ("libraries/tipcheckstore/src", "libraries/upstoxday/src", "libraries/tipcheckrecompute/src",
               "libraries/tipcheckxbrl/src", "libraries/nsebhavcopy/src", "libraries/tipcheckmarket/src",
               "libraries/tipcheckchecks/src", "sidecar/src"):
    sys.path.insert(0, str(ROOT / source))

import upstoxday  # noqa: E402
import upstoxday.vendor  # noqa: E402
from tipchecksidecar import __main__ as entry  # noqa: E402
from tipcheckstore import connect, set_schema_meta  # noqa: E402
from tipcheckstore.save import Answer, Measure, RunSpec, save_run  # noqa: E402

FAKE = Path(os.environ["FAKE_UPSTOX_DIR"])
SEEDED = "2026-12-14T00:00:00+05:30"

# The real sidecar logs every request from its own thread (ThreadingHTTPServer), through entry.log.
# print_token below writes its two pieces straight to stderr, with a real gap between them, to force
# Node to see them as separate chunks - but without this lock another thread's log line can land in
# that gap and split what should be one line into two, which no downstream joining can undo.
_STDERR_LOCK = threading.Lock()
_log = entry.log


def _locked_log(line: str) -> None:
    with _STDERR_LOCK:
        _log(line)


entry.log = _locked_log


def _no_real_fetch(*_args, **_kwargs):
    raise RuntimeError("the real fetch was used in a test")


upstoxday.vendor.urllib_fetch = _no_real_fetch


def plan() -> dict:
    return json.loads((FAKE / "plan.json").read_text())


def fetch(url: str, headers) -> upstoxday.Reply:
    said = plan()
    token = headers["Authorization"].removeprefix("Bearer ")
    with open(FAKE / "asked.jsonl", "a") as asked:
        expected = hashlib.sha256(token.encode()).hexdigest() == said["token_sha256"]
        asked.write(json.dumps({"url": url, "expected_token": expected}) + "\n")
    if said.get("print_token"):
        half = len(token) // 2
        with _STDERR_LOCK:
            for piece in (f"a bug printing {token[:half]}", f"{token[half:]} in two pieces\n"):
                os.write(2, piece.encode())
                time.sleep(0.05)
    while (FAKE / "hold").exists():
        time.sleep(0.02)
    if said.get("only") and said["only"] not in url:
        said = {key: value for key, value in said.items() if key not in ("raise", "status")}
    if said.get("raise") == "timeout":
        raise TimeoutError(f"timed out sending 'Bearer {token}'")
    if said.get("status", 200) != 200:
        return upstoxday.Reply(said["status"], json.dumps({"status": "error", "errors": [
            {"error_code": "UDAPI100050", "message": token, "invalid_value": token}]}).encode())
    last, first = (date.fromisoformat(day) for day in re.search(r"/days/1/([\d-]+)/([\d-]+)$", url).groups())
    first = max(first, date.fromisoformat(said.get("first", "2026-01-01")))
    last = min(last, date.fromisoformat(said["last"]))
    candles = []
    while first <= last:
        if first.weekday() < 5:
            close = round((100 + first.toordinal() % 7) * said.get("scale", 1), 2)
            candles.append([f"{first}T00:00:00+05:30", close, close + 2, close - 2, close, 1000, 0])
        first += timedelta(days=1)
    return upstoxday.Reply(200, json.dumps(
        {"status": "success", "data": {"candles": candles[::-1]}}).encode())


def make_up_store(db: Path) -> None:
    """MADEUPCO has a little of everything; BLANKCO, NOISINCO and ALOANBANK are each short of something;
    SOFTCO alone has a sector index."""
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db)
    with conn:
        set_schema_meta(conn, "seed_version", "made-up")
        conn.executemany("INSERT INTO company (company_id, display_name, sector, created_at) VALUES (?, ?, ?, ?)", [
            (1, "MADEUPCO", "Made-up goods", SEEDED), (2, "BLANKCO", None, SEEDED),
            (3, "NOISINCO", None, SEEDED), (4, "ALOANBANK", "Banks", SEEDED),
            (5, "SOFTCO", "Information Technology", SEEDED)])
        conn.executemany("INSERT INTO company_alias (company_id, kind, value, valid_from, valid_to) VALUES (?, ?, ?, ?, ?)", [
            (1, "nse_symbol", "MADEUPCO", None, None), (1, "isin", "INE000A01019", "2020-01-01", "2025-08-12"),
            (1, "isin", "INE000A01027", "2025-08-12", None), (2, "nse_symbol", "BLANKCO", None, None),
            (2, "isin", "INE000B01017", None, None), (3, "nse_symbol", "NOISINCO", None, None),
            (3, "isin", "INE000C01015", None, "2024-01-01"), (4, "nse_symbol", "ALOANBANK", None, None),
            (4, "isin", "INE000D01013", None, None), (5, "nse_symbol", "SOFTCO", None, None),
            (5, "isin", "INE000E01011", None, None)])

        def source(kind: str, locator: str, outcome: str = "content") -> int:
            return conn.execute("INSERT INTO source (kind, locator, fetched_at, outcome) VALUES (?, ?, ?, ?)",
                                (kind, locator, SEEDED, outcome)).lastrowid

        quarters = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
        for company, form in ((1, "indas"), (4, "banking")):
            for period in quarters:
                absent = company == 1 and period == quarters[0]
                filing = source("nse_results_xbrl", f"results/{company}/{period}.xml", "absent" if absent else "content")
                conn.execute("INSERT INTO filing (company_id, kind, period_end, basis, xbrl_format, source_id)"
                             " VALUES (?, 'results', ?, 'C', ?, ?)", (company, period, None if absent else form, filing))
                shares = conn.execute("INSERT INTO filing (company_id, kind, period_end, broadcast_at, source_id)"
                                      " VALUES (?, 'shareholding', ?, ?, ?)",
                                      (company, period, f"{period}T17:00:00+05:30",
                                       source("nse_shp_xbrl", f"shp/{company}/{period}.xml"))).lastrowid
                conn.execute("INSERT INTO shareholding (filing_id, total_shares, promoter_shares, promoter_pct,"
                             " enc_status, enc_shares) VALUES (?, 1000, 510, 51.0, 'number', 51)", (shares,))
        listed = source("nse_ca_list", "made-up actions")
        conn.execute("INSERT INTO corporate_action (company_id, ex_date, kind, ratio_num, ratio_den, source_id)"
                     " VALUES (1, '2025-09-26', 'split', 4, 1, ?)", (listed,))
        paper = source("study_file", "made-up news")
        conn.execute("INSERT INTO news_item (company_id, published_at, title, source_id)"
                     " VALUES (1, '2026-10-12T18:28:00+05:30', 'A made-up resignation', ?)", (paper,))
        checks = ("results_quality", "price_reaction", "vs_market", "valuation", "balance_sheet", "risks_news", "breakouts")
        conn.executemany("INSERT INTO check_def (check_id, version, title) VALUES (?, 'study:made-up', ?)",
                         [(check, check) for check in checks])
        conn.executemany("INSERT INTO measure_def (name, label, unit, check_id) VALUES (?, ?, 'x', ?)", [
            ("reaction_return", "reaction", "price_reaction"), ("fwd21_x_nb", "a month", "vs_market"),
            ("profit", "profit", "results_quality"), ("pe", "P/E", "valuation"),
            ("window_from", "from", "risks_news"), ("window_to", "to", "risks_news")])

    def answers(company: int, check: str, *rows: Answer) -> None:
        save_run(conn, RunSpec(company_id=company, check_id=check, version="study:made-up", origin="study_import",
                               started_at=SEEDED, study_id="made-up", data_as_of="2026-09-30"), list(rows))

    def answer(company: int, check: str, period: str, *measures: Measure, **words) -> Answer:
        return Answer(company, check, f"release/{period}/C", period, measures=measures, inputs=[("source", paper)], **words)

    early = {"status": "before_price_history", "reason": "the price history the study used starts 1 February 2026"}
    answers(1, "price_reaction", *(answer(1, "price_reaction", period, **early) for period in quarters[:3]),
            *(answer(1, "price_reaction", period, Measure("reaction_return", 3.2), code="followed") for period in quarters[3:6]),
            answer(1, "price_reaction", quarters[6], status="too_recent", reason="a month had not passed by the data date"))
    answers(1, "vs_market", answer(1, "vs_market", quarters[6], status="too_recent", reason="neither forward window is complete"))
    answers(1, "risks_news", answer(1, "risks_news", quarters[6], Measure("window_from", text="2026-10-09"),
                                    Measure("window_to", text="2026-10-26"), code="flagged"))
    for company in (1, 4):
        answers(company, "results_quality", answer(company, "results_quality", quarters[6], Measure("profit", 1.5e8), code="up"))
        answers(company, "valuation", answer(company, "valuation", quarters[6], Measure("pe", 21.4)))
        answers(company, "balance_sheet", answer(company, "balance_sheet", quarters[6]))
    conn.close()


XBRL = (
    ROOT / "libraries" / "tipcheckxbrl" / "tests" / "fixtures" / "raw",
    ROOT / "libraries" / "tipcheckrecompute" / "tests" / "fixtures" / "raw",
)
ARCHIVE = "https://nsearchives.nseindia.in/corporate/xbrl/"
FILES = ROOT / "libraries" / "tipcheckchecks" / "tests" / "fixtures" / "nse"
SERVED = {  # risks and news' archive files, by name: the checks' own test copies
    "REG1_IND291226.csv": FILES / "REG1_IND291226.csv",
    "EQUITY_L.csv": FILES / "EQUITY_L.csv",
    "Online_announcements.xml": FILES / "Online_announcements.20261229.xml",
}


class _Got:
    def __init__(self, body: bytes) -> None:
        self.body = body


class _Failed:
    def __init__(self, reason: str) -> None:
        self.reason = reason


class _Cli:
    """nsefilings' `Client.get`, answering from the fixture filings and risks and news' archive
    files; every URL asked is logged."""

    def get(self, url, referer):
        with open(FAKE / "nse-asked.txt", "a") as asked:
            asked.write(url + "\n")
        name = url.rsplit("/", 1)[-1]
        if name in SERVED:
            return _Got(SERVED[name].read_bytes())
        found = [path for root in XBRL for path in root.rglob(name)]
        return _Got(found[0].read_bytes()) if found else _Failed("not among the fixtures")


def fake_nse() -> SimpleNamespace:
    """nsefilings' shape; it never opens a connection."""
    client = SimpleNamespace(
        Got=_Got, NotFound=type("NotFound", (), {}), Failed=_Failed, Refused=type("Refused", (Exception,), {}),
        MarketHours=type("MarketHours", (Exception,), {}), ARCHIVE_PREFIX=ARCHIVE,
        REF_INTEGRATED="https://www.nseindia.in/companies-listing/corporate-integrated-filing",
        archive_url_ok=lambda url: url.startswith(ARCHIVE), state_dir=lambda: FAKE / "nsefilings-state")
    return SimpleNamespace(client=client)


def main() -> int:
    if os.environ.get("FAKE_UPSTOX_MADE_UP"):
        db = Path(sys.argv[sys.argv.index("--db") + 1])
        if not db.exists():
            make_up_store(db)
    refresh = functools.partial(upstoxday.refresh, fetch=fetch, pacer=upstoxday.Pacer(0.0),
                                now=lambda: datetime.fromisoformat(plan()["at"]))
    entry.Sidecar = functools.partial(entry.Sidecar, refresh=refresh)
    evening = datetime(2026, 12, 29, 21, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    entry.CheckRuns = functools.partial(entry.CheckRuns, nse=fake_nse(), nse_cli=_Cli(), clock=lambda: evening)
    return entry.main()


if __name__ == "__main__":
    sys.exit(main())
