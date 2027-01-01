"""Put made-up prices in a store as a pull leaves them, and a made-up market file beside it, so that
the against-the-market check has something to read: `made_up_market.py <tipcheck.sqlite> <company id>`.

No price here is real. The company, NIFTYBEES and the company's sector index each rise by the same
share every weekday from 2018 to 29 December 2026; the market file holds the last 200 of them for four
made-up shares, one of which keeps jumping and one of which costs half a rupee."""

import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
for package in ("tipcheckstore", "upstoxday", "nsebhavcopy", "tipcheckmarket"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

from tipcheckmarket import MarketFile, averages
from tipcheckmarket.rule import Session
from tipcheckstore import connect
from upstoxday import NIFTYBEES, company_instrument, company_sector

LAST = date(2026, 12, 29)
SHARES = {
    "ALPH": lambda i: 100 + i,
    "BETA": lambda i: 300 - i,
    "GAMM": lambda i: 100 if i % 5 else 50,
    "PENY": lambda i: 0.5,
}


def main(db: Path, company_id: int) -> None:
    conn = connect(db)
    every = (date(2018, 1, 1) + timedelta(days=i) for i in range((LAST - date(2018, 1, 1)).days + 1))
    days = [day.isoformat() for day in every if day.weekday() < 5]
    _, sector = company_sector(conn, company_id)
    with conn:
        for key, daily in ((company_instrument(conn, company_id), 0.002), (NIFTYBEES, 0.0005), (sector.key, 0.001)):
            series = conn.execute(
                "INSERT INTO price_series (instrument_key, vendor, adjustment, first_date, last_date, fetched_at)"
                " VALUES (?, 'upstox', 'vendor_adjusted', ?, ?, '2026-12-29T20:30:00+05:30')",
                (key, days[0], days[-1])).lastrowid
            conn.executemany("INSERT INTO price_bar VALUES (?, ?, ?, ?, ?, ?, 1)",
                             [(series, day, *[10 * (1 + daily) ** i] * 4) for i, day in enumerate(days)])
    conn.close()

    shares = [(f"INE{name}01011", name) for name in SHARES]
    sessions = [Session(day, shares, [close(i) for close in SHARES.values()]) for i, day in enumerate(days[-200:])]
    market = MarketFile.write(db.parent)
    for session in sessions:
        market.put_session(session, "made-up.csv", "0" * 64)
    market.put_averages(averages(sessions, [], []))
    market.conn.execute("COMMIT")
    market.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]))
