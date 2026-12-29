"""What these tests share: a made-up Upstox, a clock that only moves when told, and a small store.

Every price here is invented. Nothing opens a socket: the fetch is `FakeUpstox`, which answers in
the shape Upstox's documentation gives.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "libraries" / "tipcheckstore" / "src"))
sys.path.insert(0, str(ROOT / "libraries" / "upstoxday" / "src"))

from upstoxday import Pacer, Reply, refresh
from upstoxday.vendor import IST

KEY = "NSE_EQ|INE000A01001"
OLD_ISIN_KEY = "NSE_EQ|INE000A01019"
TOKEN = "FAKE-TOKEN.do-not-leak.0123456789"
_URL = re.compile(r"https://api\.upstox\.com/v3/historical-candle/([^/]+)/days/1/([\d-]+)/([\d-]+)")


def answer(candles: list) -> Reply:
    return Reply(200, json.dumps({"status": "success", "data": {"candles": candles}}).encode())


def refusal(status: int, code: str, message: str = "made up") -> Reply:
    """The documented error answer, quoting the token back where Upstox could."""
    return Reply(status, json.dumps({"status": "error", "errors": [{
        "error_code": code, "message": message, "property_path": None, "invalid_value": TOKEN,
    }]}).encode())


def weekdays(first: str, last: str) -> list[str]:
    day, end, out = date.fromisoformat(first), date.fromisoformat(last), []
    while day <= end:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


class Clock:
    """The time in IST. `step` seconds pass each time it is read, as they do between requests."""

    def __init__(self, at: str, step: int = 0) -> None:
        self.set(at)
        self.step = step

    def set(self, at: str) -> None:
        self.at = datetime.fromisoformat(at).replace(tzinfo=IST)

    def __call__(self) -> datetime:
        at = self.at
        self.at += timedelta(seconds=self.step)
        return at


class FakeUpstox:
    """Serves `bars` for whatever range is asked; `script` holds replies or errors to give first."""

    def __init__(self) -> None:
        self.bars: dict[str, list] = {}
        self.script: list = []
        self.calls: list[tuple[str, str, str]] = []
        self.headers: list[dict] = []

    def trade(self, days: list[str], price: float = 100.0) -> None:
        for number, day in enumerate(days):
            close = round(price + number * 0.05, 2)
            self.bars[day] = [close - 1, close + 2, close - 2, close, 1000 + number]

    def split(self, factor: float) -> None:
        for bar in self.bars.values():
            bar[:4] = [round(price / factor, 2) for price in bar[:4]]
            bar[4] = bar[4] * factor

    def __call__(self, url: str, headers) -> Reply:
        key, last, first = _URL.fullmatch(url).groups()
        self.calls.append((unquote(key), first, last))
        self.headers.append(dict(headers))
        if self.script:
            step = self.script.pop(0)
            if isinstance(step, Exception):
                raise step
            if step is not None:
                return step
        return answer([[f"{day}T00:00:00+05:30", *bar, 0]
                       for day, bar in sorted(self.bars.items(), reverse=True) if first <= day <= last])


class Desk:
    """A store, its data folder, the fake vendor and the clock, with `refresh` bound to them."""

    def __init__(self, folder: Path, conn) -> None:
        self.folder = folder
        self.db = folder / "tipcheck.sqlite"
        self.conn = conn
        self.upstox = FakeUpstox()
        self.clock = Clock("2026-12-24T21:00:00")
        self.pacer = Pacer(clock=lambda: 0.0, sleep=lambda _: None, spacing=0.0)

    def refresh(self, key: str = KEY, token: str = TOKEN, **options):
        options = {"fetch": self.upstox, "now": self.clock, "pacer": self.pacer, **options}
        return refresh(self.db, self.folder, key, token, **options)

    def rows(self, sql: str, *args) -> list[tuple]:
        return [tuple(row) for row in self.conn.execute(sql, args)]

    def sources(self) -> list[tuple]:
        return self.rows("SELECT outcome, detail FROM source WHERE kind = 'upstox_day' ORDER BY source_id")

    def files(self) -> list[Path]:
        return sorted(path for path in (self.folder / "raw").rglob("*") if path.is_file())

    def current(self, key: str = KEY) -> list[tuple]:
        return self.rows("SELECT series_id, first_date, last_date FROM price_series"
                         " WHERE instrument_key = ? AND superseded_by IS NULL", key)

    def everything(self) -> tuple:
        """The store's rows and the folder's files, to show that a call wrote nothing."""
        tables = ("source", "price_series", "price_bar", "check_run", "result", "measure")
        return ({t: self.rows(f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables},
                {path.name: path.read_bytes() for path in self.files()})

    def action(self, kind: str, ex_date: str) -> None:
        with self.conn:
            source = self.conn.execute(
                "INSERT INTO source (kind, locator, fetched_at) VALUES ('nse_ca_list', ?, ?)",
                (f"{kind} {ex_date}", "2026-12-01T00:00:00+05:30")).lastrowid
            self.conn.execute(
                "INSERT INTO corporate_action (company_id, ex_date, kind, ratio_num, ratio_den, source_id)"
                " VALUES (1, ?, ?, 2, 1, ?)", (ex_date, kind, source))
