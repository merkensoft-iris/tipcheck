"""Asking NSE for one session's file, politely, and saying in words what came back.

`http_get` is the only function here that opens a socket. `Client` paces it, retries it at most
once, and turns its reply into one of four outcomes: `content` (the CSV inside the zip), `absent`,
`failed` or `refused`. A refusal is final: nothing here tries a second way in.
"""

from __future__ import annotations

import http.client
import io
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass
from datetime import date
from typing import Callable

URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{:%Y%m%d}_F_0000.csv.zip"
USER_AGENT = "bhavcopy-fetcher/0.1 (Python urllib)"
TIMEOUT_SECONDS = 30.0
MIN_GAP_SECONDS = 3.0
MAX_BYTES = 64 * 1024 * 1024
"""Far above a real day's file, zipped or not; it only stops a runaway answer."""

REFUSED_STATUSES = (401, 403, 429)


@dataclass(frozen=True)
class Reply:
    status: int
    content_type: str
    body: bytes


@dataclass(frozen=True)
class Answer:
    outcome: str  # content | absent | failed | refused
    detail: str
    csv: bytes | None = None


def file_url(day: date) -> str:
    return URL.format(day)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer to report, not a trail to follow to some other page or host."""

    def redirect_request(self, *args, **kwargs):
        return None


def http_get(url: str) -> Reply:
    """One plain GET, straight to the host. Any HTTP status is a Reply; no answer is an OSError
    (a TimeoutError when it was the time limit)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        try:
            response = opener.open(request, timeout=TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read(MAX_BYTES + 1)
            return Reply(response.status, response.headers.get("Content-Type") or "", body)
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise TimeoutError(str(error.reason)) from error
        raise
    except http.client.HTTPException as error:
        raise OSError(f"{type(error).__name__}: {error}") from error


class Client:
    """One request at a time, at least `MIN_GAP_SECONDS` after the last one ended."""

    def __init__(
        self,
        get: Callable[[str], Reply] = http_get,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self._get = get
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_ended: float | None = None

    def fetch(self, day: date) -> Answer:
        url = file_url(day)
        trouble: list[str] = []
        while len(trouble) < 2:  # a time-out or a 5xx earns one more try, nothing else does
            try:
                reply = self._paced_get(url)
            except TimeoutError:
                trouble.append("timed out")
                continue
            except OSError as error:
                trouble.append(f"no answer ({error})")
                break
            if reply.status < 500:
                return classify(reply, url)
            trouble.append(f"HTTP {reply.status}")
        return Answer("failed", f"{', then '.join(trouble)} from {url}")

    def _paced_get(self, url: str) -> Reply:
        if self._last_ended is not None:
            wait = MIN_GAP_SECONDS - (self._monotonic() - self._last_ended)
            if wait > 0:
                self._sleep(wait)
        try:
            return self._get(url)
        finally:
            self._last_ended = self._monotonic()


def classify(reply: Reply, url: str) -> Answer:
    """What a reply below 500 means."""
    said = f"HTTP {reply.status}, {reply.content_type or 'no content type'}"
    if reply.status == 404:
        return Answer("absent", f"{said}: no file at {url} (a holiday, or not published yet)")
    if reply.status in REFUSED_STATUSES or 300 <= reply.status < 400:
        return Answer("refused", f"{said} from {url}: {_glimpse(reply.body)}")
    if reply.status != 200:
        return Answer("failed", f"{said} from {url}: {_glimpse(reply.body)}")
    if "html" in reply.content_type.lower() or reply.body.lstrip()[:1] == b"<":
        return Answer(
            "refused", f"{said} from {url}: a web page, not a zip: {_glimpse(reply.body)}"
        )
    try:
        return Answer("content", f"{said} from {url}", unzip(reply.body))
    except (ValueError, zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError) as error:
        return Answer("failed", f"{said} from {url}: not a usable zip ({error})")


def unzip(body: bytes) -> bytes:
    """The one CSV inside a zip of NSE's, checked against the zip's own CRC."""
    if len(body) > MAX_BYTES:
        raise ValueError("larger than any bhavcopy")
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"{len(names)} CSV files inside, expected 1")
        if archive.getinfo(names[0]).file_size > MAX_BYTES:
            raise ValueError("the CSV inside is larger than any bhavcopy")
        return archive.read(names[0])


def _glimpse(body: bytes) -> str:
    text = " ".join(body[:400].decode("utf-8", "replace").split())
    return repr(text[:200]) if text else "an empty body"
