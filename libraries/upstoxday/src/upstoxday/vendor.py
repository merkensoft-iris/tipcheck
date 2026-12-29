"""One request to Upstox's Historical Candle Data V3, and what its answer means.

The access token passes through here as an argument and leaves only in the request's
`Authorization` header. Nothing raised from this module carries a word Upstox or the network
layer wrote: an exception's text can quote a header and an error answer can quote the value it
refused, so every failure is put in this module's own words.
"""

from __future__ import annotations

import http.client
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Mapping
from urllib.parse import quote

IST = timezone(timedelta(hours=5, minutes=30))
API = "https://api.upstox.com/v3/historical-candle"
TIMEOUT_SECONDS = 30.0
MAX_ANSWER_BYTES = 8 * 1024 * 1024  # a decade of day candles is about a quarter of a megabyte
MIN_SPACING_SECONDS = 3.0

# RFC 6750's characters for a bearer token. It also means a token can never break out of its
# header, and is spelled the same inside a JSON string as outside one.
_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{1,4096}")
_ERROR_CODE = re.compile(r"UDAPI[0-9]{1,8}")


@dataclass(frozen=True)
class Reply:
    """What a fetch returns for any HTTP answer, a refusal included."""

    status: int
    body: bytes


# (url, headers) -> Reply. It raises only when there was no answer at all.
Fetch = Callable[[str, Mapping[str, str]], Reply]


@dataclass(frozen=True)
class Bar:
    session_date: str
    open: float
    high: float
    low: float
    close: float
    volume: float | None

    @property
    def prices(self) -> tuple[float, float, float, float]:
        return (self.open, self.high, self.low, self.close)


class VendorFailure(Exception):
    """No usable answer. `outcome` is the `source` row's; `kind` is the word a caller switches on."""

    def __init__(self, kind: str, outcome: str, words: str) -> None:
        super().__init__(words)
        self.kind = kind
        self.outcome = outcome
        self.words = words


class Pacer:
    """Keeps requests at least `spacing` seconds apart, whichever thread or instrument asks."""

    def __init__(self, spacing: float = MIN_SPACING_SECONDS, *,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._spacing = spacing
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last: float | None = None

    def wait(self) -> None:
        # The lock is held through the sleep, so waiting threads leave one at a time.
        with self._lock:
            while self._last is not None:
                left = self._last + self._spacing - self._clock()
                if left <= 0:
                    break
                self._sleep(left)
            self._last = self._clock()


PACER = Pacer()  # the process's one pacer


def token_is_usable(token: str) -> bool:
    return bool(_TOKEN.fullmatch(token))


def instrument_url(instrument_key: str) -> str:
    return f"{API}/{quote(instrument_key, safe='')}/"


def candle_url(instrument_key: str, first: date, last: date) -> str:
    """Both dates are inclusive, and Upstox takes the later one first."""
    return f"{instrument_url(instrument_key)}days/1/{last.isoformat()}/{first.isoformat()}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003 - the stdlib's signature
        return None  # the 3xx then comes back as an answer, and the token goes nowhere else


def urllib_fetch(url: str, headers: Mapping[str, str],
                 opener: urllib.request.OpenerDirector | None = None) -> Reply:
    """The real fetch: one GET, no redirect followed, any HTTP status returned as a Reply."""
    opener = opener or urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, method="GET")
    for name, value in headers.items():
        request.add_unredirected_header(name, value)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as answer:
            return Reply(answer.status, answer.read(MAX_ANSWER_BYTES + 1))
    except urllib.error.HTTPError as err:
        with err:
            return Reply(err.code, err.read(64 * 1024))


def ask(url: str, token: str, fetch: Fetch) -> bytes:
    """The body of a 200 answer, as served, or VendorFailure in this module's own words."""
    headers = {
        "Accept": "application/json",
        "User-Agent": "day-candles/1",
        "Authorization": f"Bearer {token}",
    }
    reply = failure = None
    try:
        reply = fetch(url, headers)
    except Exception as exc:  # noqa: BLE001 - whatever it is, it becomes a failure in words
        failure = _no_answer(exc)
    # Raised out here so that the original, whose text may quote a header, is not chained to it.
    if failure is not None:
        raise failure
    if reply.status != 200:
        raise _refusal(reply)
    if len(reply.body) > MAX_ANSWER_BYTES:
        raise VendorFailure("malformed", "failed", "Upstox's answer was too large to be day candles")
    if _carries(reply.body, token):
        raise VendorFailure("malformed", "failed",
                            "Upstox's answer carried the access token, so it was not kept")
    return reply.body


def _no_answer(exc: Exception) -> VendorFailure:
    cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(cause, TimeoutError):
        words = "Upstox did not answer in time"
    elif isinstance(cause, (OSError, http.client.HTTPException)):
        words = f"Upstox could not be reached ({type(cause).__name__})"
    else:
        words = f"the request to Upstox failed ({type(exc).__name__})"
    return VendorFailure("unavailable", "failed", words)


def _refusal(reply: Reply) -> VendorFailure:
    status = reply.status
    code = _error_code(reply.body)
    said = f"HTTP {status}, {code}" if code else f"HTTP {status}"
    if status in (401, 403):
        return VendorFailure("token_refused", "refused", f"Upstox refused the sign-in ({said})")
    if status == 429:
        return VendorFailure("rate_limited", "refused", f"Upstox refused: too many requests ({said})")
    if status == 404:
        return VendorFailure("absent", "absent", f"Upstox has nothing at this address ({said})")
    if status >= 500:
        return VendorFailure("unavailable", "failed", f"Upstox had an error of its own ({said})")
    if 300 <= status < 400:
        return VendorFailure("refused", "refused",
                             f"Upstox answered with a redirect, which is not followed ({said})")
    return VendorFailure("refused", "refused", f"Upstox refused the request ({said})")


def _error_code(body: bytes) -> str | None:
    """The documented `UDAPI...` code and nothing else: the message and the refused value beside
    it are Upstox's to fill in, and could quote the token back."""
    try:
        code = json.loads(body)["errors"][0]["error_code"]
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        return None
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else None


def _carries(body: bytes, token: str) -> bool:
    if token.encode("ascii") in body:
        return True
    try:  # and spelled with \u escapes
        return token in json.dumps(json.loads(body), ensure_ascii=False)
    except (ValueError, RecursionError):
        return False


def parse(body: bytes, first: date, last: date) -> list[Bar]:
    """The answer's bars, oldest first, or VendorFailure if any of it is not as documented.

    One bad candle refuses the whole answer: a series with a quietly missing day is worse than no
    new series. A candle outside the dates asked for is left out - that is what keeps a session
    still being traded out of the store even if Upstox serves it unasked.
    """
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise _malformed("is not JSON") from None
    data = payload.get("data") if isinstance(payload, dict) else None
    candles = data.get("candles") if isinstance(data, dict) else None
    if not isinstance(candles, list) or payload.get("status") != "success":
        raise _malformed("has no list of candles")
    bars: dict[str, Bar] = {}
    for number, candle in enumerate(candles, start=1):
        day = _session_date(candle)
        if day is None:
            raise _malformed(f"has no readable date on candle {number}")
        if not first <= day <= last:
            continue
        key = day.isoformat()
        if key in bars:
            raise _malformed(f"has two candles for {key}")
        numbers = [_number(value) for value in candle[1:5]]
        volume = _number(candle[5])
        if any(price is None or price <= 0 for price in numbers):
            raise _malformed(f"has a price that is not a price on {key}")
        if candle[5] is not None and (volume is None or volume < 0):
            raise _malformed(f"has a volume that is not a volume on {key}")
        bars[key] = Bar(key, *numbers, volume)
    return [bars[key] for key in sorted(bars)]


def _malformed(what: str) -> VendorFailure:
    return VendorFailure("malformed", "failed", f"Upstox's answer {what}")


def _session_date(candle: object) -> date | None:
    if not isinstance(candle, list) or len(candle) < 6 or not isinstance(candle[0], str):
        return None
    try:
        at = datetime.fromisoformat(candle[0])
        return None if at.tzinfo is None else at.astimezone(IST).date()
    except (ValueError, OverflowError):
        return None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None
