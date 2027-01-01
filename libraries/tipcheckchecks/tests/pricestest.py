"""What the tests of the checks that read prices share: a made-up company, its prices, the Nifty's, its
sector's and a made-up market, over the weekdays of 2026. No price here is real."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

import checkstest  # noqa: F401  (puts the libraries on the path)
from tipcheckchecks import run_checks
from tipcheckmarket import MarketFile
from tipcheckmarket.rule import Session, averages
from tipcheckxbrl.run import IST
from upstoxday import NIFTYBEES, SECTOR_INDICES, company_instrument

CLOCK = datetime(2026, 12, 29, 21, 0, tzinfo=IST)  # a Tuesday evening, its session final
NIFTY_IT = SECTOR_INDICES["Information Technology"].key
RELEASED = "2026-07-30T18:05:00+05:30"  # a Thursday evening: bought at Friday's close
BOUGHT = "2026-07-31"


def weekdays(first: str, last: str) -> list[str]:
    day, end, days = date.fromisoformat(first), date.fromisoformat(last), []
    while day <= end:
        if day.weekday() < 5:
            days.append(day.isoformat())
        day += timedelta(days=1)
    return days


DAYS = weekdays("2026-01-01", "2026-12-29")


def rising(daily: float, days=DAYS) -> dict[str, float]:
    return {day: 100 * (1 + daily) ** i for i, day in enumerate(days)}


STOCK, NIFTY, SECTOR = rising(0.002), rising(0.0005), rising(0.001)


def hold(conn, key, closes, fetched_at="2026-12-29T20:30:00+05:30", supersedes=None, opens=None) -> int:
    """Put made-up closes in the store as a pull would have left them, each day opening at its close or as `opens` says."""
    days = sorted(closes)
    with conn:
        series = conn.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, first_date, last_date, fetched_at)"
            " VALUES (?, 'upstox', 'vendor_adjusted', ?, ?, ?)", (key, days[0], days[-1], fetched_at)).lastrowid
        conn.executemany("INSERT INTO price_bar (series_id, session_date, open, high, low, close, volume)"
                         " VALUES (?, ?, ?, ?, ?, ?, 1)", [(series, d, (opens or {}).get(d, closes[d]), *[closes[d]] * 3) for d in days])
        if supersedes:
            conn.execute("UPDATE price_series SET superseded_by = ? WHERE series_id = ?", (series, supersedes))
    return series


def hold_market(data_dir, days=DAYS) -> dict[str, dict[str, float]]:
    """A made-up market of five: two ordinary, one that falls by half in a day, one under a rupee, and
    one that stops trading. Its averages are worked out by the library's own rule."""
    closes = {"ALPH": rising(0.003), "BETA": rising(-0.001), "GAMM": rising(0.001), "PENY": rising(0.0), "STOP": rising(0.002)}
    closes["GAMM"] = {d: c / 2 if d >= "2026-08-14" else c for d, c in closes["GAMM"].items()}
    closes["PENY"] = dict.fromkeys(DAYS, 0.55)
    closes["STOP"] = {d: c for d, c in closes["STOP"].items() if d < "2026-08-20"}
    sessions = []
    for day in days:
        names = [name for name in closes if day in closes[name]]
        sessions.append(Session(day, [(f"INE{name}01011", name) for name in names], [round(closes[name][day], 2) for name in names]))
    market = MarketFile.write(data_dir)
    for session in sessions:
        market.put_session(session, "made-up.csv", "0" * 64)
    market.put_averages(averages(sessions, [], []))
    market.conn.execute("COMMIT")
    market.close()
    return closes


@pytest.fixture
def made_up(store, data_dir):
    """A company in Information Technology with one release, and a year of its own, the Nifty's and its
    sector's prices. `release` adds a release; `run` runs one check and gives its step."""
    with store:
        cid = store.execute("INSERT INTO company (display_name, sector, created_at) VALUES ('MADEUP', 'Information Technology', ?)", (RELEASED,)).lastrowid
        store.execute("INSERT INTO company_alias (company_id, kind, value) VALUES (?, 'isin', 'INE999X01019')", (cid,))

    def release(period_end: str, released_at: str | None, basis="C") -> int:
        with store:
            source = store.execute("INSERT INTO source (kind, locator, fetched_at) VALUES ('nse_results_xbrl', ?, ?)",
                                   (f"made-up/{period_end}/{released_at}", RELEASED)).lastrowid
            return store.execute("INSERT INTO filing (company_id, kind, period_end, period_months, basis, broadcast_at, source_id)"
                                 " VALUES (?, 'results', ?, 3, ?, ?, ?)", (cid, period_end, basis, released_at, source)).lastrowid

    def run(check, clock=CLOCK):
        return run_checks(store, cid, data_dir, checks=[check], clock=lambda: clock, now=lambda: clock.isoformat()).snapshot()["steps"][0]

    release("2026-06-30", RELEASED)
    return SimpleNamespace(conn=store, id=cid, key=company_instrument(store, cid), release=release, run=run, data=data_dir)


def hold_all(m, stock=STOCK, **kw):
    hold(m.conn, NIFTYBEES, NIFTY)
    hold(m.conn, NIFTY_IT, SECTOR)
    return hold(m.conn, m.key, stock, **kw)


def value(answer, name):
    m = answer["measures"][name]
    assert m["status"] == "ok", (name, m["status"], m["reason"])
    return m["text"] if m["value"] is None else m["value"]


def gap(answer, name):
    m = answer["measures"][name]
    assert m["value"] is None and m["text"] is None
    return m["status"], m["reason"]


def move(closes, window, bought=BOUGHT):
    return 100 * (closes[DAYS[DAYS.index(bought) + window]] / closes[bought] - 1)
