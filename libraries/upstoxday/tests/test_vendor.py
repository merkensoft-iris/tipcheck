"""One request and its answer: what is refused, how requests are paced, and where the token goes."""

from __future__ import annotations

import email.message
import io
import json
import logging
import traceback
import urllib.error
import urllib.request
import urllib.response
from datetime import date

import pytest

from upstoxday import Pacer, RefreshFailed, Reply, raw, vendor
from upstoxtest import KEY, TOKEN, answer, refusal, weekdays

FIRST, LAST = date(2026, 12, 1), date(2026, 12, 24)
GOOD = ["2026-12-24T00:00:00+05:30", 99.0, 102.0, 98.0, 100.0, 1000, 0]


# --- the request ---------------------------------------------------------------------


def test_the_url_is_the_documented_one():
    assert vendor.candle_url("NSE_INDEX|Nifty 50", FIRST, LAST) == (
        "https://api.upstox.com/v3/historical-candle/NSE_INDEX%7CNifty%2050/days/1/2026-12-24/2026-12-01")


class CannedHttps(urllib.request.HTTPSHandler):
    """urllib's own machinery with the socket taken out: it answers 302 to whatever is asked."""

    def __init__(self):
        super().__init__()
        self.asked = []

    def https_open(self, request):
        self.asked.append(request)
        headers = email.message.Message()
        headers["Location"] = "https://elsewhere.example/"
        reply = urllib.response.addinfourl(io.BytesIO(b"moved"), headers, request.full_url, 302)
        reply.msg = "Found"
        return reply


def test_the_real_fetch_never_follows_a_redirect():
    https = CannedHttps()
    opener = urllib.request.build_opener(https, vendor._NoRedirect)
    url = vendor.candle_url(KEY, FIRST, LAST)
    with pytest.raises(vendor.VendorFailure, match="redirect") as failed:
        vendor.ask(url, TOKEN, lambda u, h: vendor.urllib_fetch(u, h, opener))
    assert failed.value.outcome == "refused"
    assert [request.full_url for request in https.asked] == [url]
    assert https.asked[0].get_header("Authorization") == f"Bearer {TOKEN}"


def test_requests_are_three_seconds_apart_across_threads_and_instruments():
    at, slept = [100.0], []

    def sleep(seconds):
        slept.append(seconds)
        at[0] += seconds

    pacer = Pacer(clock=lambda: at[0], sleep=sleep)
    pacer.wait()
    at[0] += 1
    pacer.wait()
    at[0] += 5
    pacer.wait()
    assert slept == [2.0]
    assert vendor.MIN_SPACING_SECONDS >= 3


def test_every_request_waits_for_the_pacer(desk):
    waits = []
    desk.pacer.wait = lambda: waits.append(len(desk.upstox.calls))
    desk.upstox.trade(["2026-12-24"])
    desk.refresh()
    assert waits == [0, 1]


# --- the answer ----------------------------------------------------------------------


@pytest.mark.parametrize("body,words", [
    (b"<html>", "is not JSON"),
    (b"[" * 100_000, "is not JSON"),
    (b"[]", "no list of candles"),
    (json.dumps({"status": "error", "data": {"candles": []}}).encode(), "no list of candles"),
    (answer([GOOD, GOOD]).body, "two candles for 2026-12-24"),
    (answer([["yesterday", *GOOD[1:]]]).body, "no readable date on candle 1"),
    (answer([["2026-12-24T00:00:00", *GOOD[1:]]]).body, "no readable date"),
    (answer([GOOD[:4]]).body, "no readable date"),
    (answer([[GOOD[0], None, *GOOD[2:]]]).body, "not a price on 2026-12-24"),
    (answer([[GOOD[0], 0, *GOOD[2:]]]).body, "not a price"),
    (answer([[GOOD[0], "99", *GOOD[2:]]]).body, "not a price"),
    (answer([[GOOD[0], float("nan"), *GOOD[2:]]]).body, "not a price"),
    (answer([[GOOD[0], 10**400, *GOOD[2:]]]).body, "not a price"),
    (answer([[*GOOD[:5], -1, 0]]).body, "not a volume"),
])
def test_an_answer_not_as_documented_is_refused_whole(body, words):
    with pytest.raises(vendor.VendorFailure, match=words):
        vendor.parse(body, FIRST, LAST)


def test_bars_come_back_oldest_first_and_only_for_the_dates_asked():
    others = [[f"2026-12-{day}T00:00:00+05:30", *GOOD[1:]] for day in ("28", "23")]
    bars = vendor.parse(answer([others[0], GOOD, others[1]]).body, FIRST, LAST)
    assert [bar.session_date for bar in bars] == ["2026-12-23", "2026-12-24"]


def test_a_raw_file_is_never_written_over(tmp_path):
    from upstoxtest import Clock
    at = Clock("2026-12-24T21:00:00")()
    first = raw.keep(tmp_path, KEY, at, b"one")
    assert raw.keep(tmp_path, KEY, at, b"one") == first
    second = raw.keep(tmp_path, KEY, at, b"two")
    assert first.endswith("/2026-12-24T210000+0530.json.gz")
    assert second.endswith("/2026-12-24T210000+0530-2.json.gz")
    assert raw.holds(tmp_path / first, b"one") and raw.holds(tmp_path / second, b"two")
    assert len(list((tmp_path / first).parent.iterdir())) == 2, "no partial file is left"


# --- failures, and the token ---------------------------------------------------------

LEAKY = f"Invalid header value b'Bearer {TOKEN}'"
FAILURES = {
    "401": (refusal(401, "UDAPI100050", f"Invalid token {TOKEN}"), "token_refused", "refused"),
    "429": (refusal(429, "UDAPI10005", TOKEN), "rate_limited", "refused"),
    "a code that is not one": (refusal(400, TOKEN), "refused", "refused"),
    "404": (Reply(404, b""), "absent", "absent"),
    "302": (Reply(302, TOKEN.encode()), "refused", "refused"),
    "503": (Reply(503, f"<p>{TOKEN}".encode()), "unavailable", "failed"),
    "time-out": (TimeoutError(LEAKY), "unavailable", "failed"),
    "time-out in urllib": (urllib.error.URLError(TimeoutError(LEAKY)), "unavailable", "failed"),
    "no network": (urllib.error.URLError(OSError(LEAKY)), "unavailable", "failed"),
    "a bug": (ValueError(LEAKY), "unavailable", "failed"),
    "malformed": (Reply(200, b"{}"), "malformed", "failed"),
    "malformed, with the token": (Reply(200, TOKEN.encode()), "malformed", "failed"),
    "escaped token": (Reply(200, json.dumps({"x": TOKEN}).replace("F", "\\u0046", 1).encode()),
                      "malformed", "failed"),
    "too large": (Reply(200, b" " * (vendor.MAX_ANSWER_BYTES + 1)), "malformed", "failed"),
}


def assert_no_token(folder, *texts) -> None:
    needles = (TOKEN, "do-not-leak")
    for text in texts:
        assert not any(needle in text for needle in needles)
    looked = 0
    for path in folder.rglob("*"):
        if path.is_file():
            looked += 1
            data = path.read_bytes()
            data += raw.gzip.decompress(data) if path.suffix == ".gz" else b""
            assert not any(needle.encode() in data for needle in needles), path
    assert looked


@pytest.mark.parametrize("name", FAILURES)
def test_a_failure_is_a_source_row_in_our_words_and_never_carries_the_token(pulled, name, capfd, caplog):
    caplog.set_level(logging.DEBUG)
    step, kind, outcome = FAILURES[name]
    pulled.upstox.script = [step]
    pulled.clock.set("2026-12-28T21:00:00")
    before = pulled.rows("SELECT * FROM price_bar"), pulled.rows("SELECT * FROM price_series")
    with pytest.raises(RefreshFailed) as failed:
        pulled.refresh()
    assert failed.value.kind == kind
    assert (pulled.rows("SELECT * FROM price_bar"), pulled.rows("SELECT * FROM price_series")) == before
    assert pulled.sources()[-1][0] == outcome and failed.value.words in pulled.sources()[-1][1]

    chain, exc = [], failed.value
    while exc is not None:
        chain += [str(exc), repr(exc), repr(vars(exc))]
        exc = exc.__cause__ or exc.__context__
    printed = capfd.readouterr()
    assert (pulled.folder / "tipcheck.sqlite-wal").exists(), "the WAL is searched too"
    assert_no_token(pulled.folder, *chain, "".join(traceback.format_exception(failed.value)),
                    printed.out, printed.err, caplog.text)


def test_the_original_error_is_not_chained_to_the_failure():
    def broken(url, headers):
        raise ValueError(LEAKY)
    with pytest.raises(vendor.VendorFailure) as failed:
        vendor.ask("https://api.upstox.com/", TOKEN, broken)
    assert failed.value.__context__ is None and failed.value.__cause__ is None


def test_a_success_never_keeps_the_token(pulled, capfd, caplog):
    caplog.set_level(logging.DEBUG)
    pulled.upstox.trade(weekdays("2026-12-28", "2026-12-29"), 101)
    pulled.clock.set("2026-12-29T21:00:00")
    done = pulled.refresh()
    assert pulled.upstox.headers[-1]["Authorization"] == f"Bearer {TOKEN}"
    printed = capfd.readouterr()
    assert_no_token(pulled.folder, repr(done), printed.out, printed.err, caplog.text)


@pytest.mark.parametrize("token", ["", "two words", "line\r\nX-Other: 1", "é"])
def test_a_token_that_cannot_be_one_is_refused_before_anything_is_asked(desk, token):
    with pytest.raises(ValueError) as refused:
        desk.refresh(token=token)
    assert desk.upstox.calls == []
    assert not token or token not in str(refused.value)
