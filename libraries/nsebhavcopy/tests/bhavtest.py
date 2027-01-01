"""What these tests share: hand-made files in NSE's column layout, and an NSE that is a list.

Not in conftest.py, because the other libraries' tests have a conftest of their own."""

from __future__ import annotations

import io
import sys
import zipfile
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for package in ("tipcheckstore", "nsebhavcopy"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

from nsebhavcopy import Client, Reply, file_url
from nsebhavcopy.load import IST

HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,"
    "FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,"
    "PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,"
    "TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
)
ALPHA, BETA, GAMMA = "INE000A01011", "INE000B01019", "INE000C01017"  # made up
MON, TUE, WED = date(2026, 9, 7), date(2026, 9, 8), date(2026, 9, 9)


def row(day, isin, symbol, series="EQ", ohlc=(100, 110, 95, 105), volume=1000) -> str:
    o, h, l, c = ohlc
    return (
        f"{day},{day},CM,NSE,STK,1,{isin},{symbol},{series},,,,,{symbol} LIMITED,"
        f"{o},{h},{l},{c},{c},{o},,{c},,,{volume},{volume * 100},10,F1,1,,,,,"
    )


OLDER_HEADER = (
    "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,"
)


def older_row(day, isin, symbol, series="EQ", ohlc=(100, 110, 95, 105), volume=1000) -> str:
    o, h, l, c = ohlc
    return (
        f"{symbol},{series},{o},{h},{l},{c},{c},{o},{volume},{volume * 100},"
        f"{day:%d}-{day:%b}-{day:%Y},10,{isin},".upper()
    )


def older(*rows: str) -> bytes:
    return ("\n".join((OLDER_HEADER, *rows)) + "\n").encode()


def bhav(*rows: str) -> bytes:
    return ("\n".join((HEADER, *rows)) + "\n").encode()


def zipped(data: bytes, name: str = "BhavCopy.csv") -> Reply:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
    return Reply(200, "application/zip", buffer.getvalue())


NOT_FOUND = Reply(404, "text/html", b"<html>Resource not found</html>")


class FakeNse:
    """Answers each date from a list, the last answer repeating; a date it has none for is a 404."""

    def __init__(self, answers: dict[date, object]):
        self.answers = {file_url(d): a if isinstance(a, list) else [a] for d, a in answers.items()}
        self.asked: list[str] = []
        self.clock = 0.0
        self.started: list[float] = []

    def get(self, url: str) -> Reply:
        self.asked.append(url)
        self.started.append(self.clock)
        self.clock += 0.5  # each request takes half a second
        left = self.answers.get(url, [NOT_FOUND])
        answer = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def sleep(self, seconds: float) -> None:
        self.clock += seconds

    def client(self) -> Client:
        return Client(self.get, sleep=self.sleep, monotonic=lambda: self.clock)


class Clock:
    """A wall clock that moves a minute each time it is read."""

    def __init__(self, start: datetime = datetime(2026, 9, 9, 20, 0, tzinfo=IST)):
        self.at = start

    def __call__(self) -> datetime:
        self.at = self.at.replace(minute=(self.at.minute + 1) % 60)
        return self.at
