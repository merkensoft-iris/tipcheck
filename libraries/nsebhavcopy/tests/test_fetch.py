"""What each kind of answer is taken to mean, and the manners of asking."""

from __future__ import annotations

import pytest

from bhavtest import ALPHA, MON, NOT_FOUND, TUE, FakeNse, bhav, row, zipped
from nsebhavcopy import Reply, file_url

GOOD = bhav(row(MON, ALPHA, "ALPHA"))


def fetch(*answers):
    nse = FakeNse({MON: list(answers)})
    return nse.client().fetch(MON), nse


def test_the_address_is_the_udiff_file_for_the_date():
    assert file_url(MON) == (
        "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_20260907_F_0000.csv.zip"
    )


def test_a_zip_gives_the_csv_inside_byte_for_byte():
    answer, _ = fetch(zipped(GOOD))
    assert (answer.outcome, answer.csv) == ("content", GOOD)


@pytest.mark.parametrize(
    "reply",
    [
        Reply(401, "text/plain", b"no"),
        Reply(403, "text/html", b"<html>Access Denied</html>"),
        Reply(429, "", b""),
        Reply(302, "", b""),
        Reply(200, "text/html", b"<html>prove you are human</html>"),
        Reply(200, "application/zip", b"\n<!DOCTYPE html>"),
    ],
)
def test_a_refusal_is_refused_and_never_retried(reply):
    answer, nse = fetch(reply, zipped(GOOD))
    assert answer.outcome == "refused"
    assert str(reply.status) in answer.detail
    assert len(nse.asked) == 1


def test_no_file_is_absent():
    answer, nse = fetch(NOT_FOUND)
    assert answer.outcome == "absent"
    assert len(nse.asked) == 1


@pytest.mark.parametrize("first", [TimeoutError(), Reply(503, "", b"")])
def test_a_time_out_or_a_5xx_is_tried_once_more(first):
    answer, nse = fetch(first, zipped(GOOD))
    assert answer.outcome == "content"
    assert len(nse.asked) == 2


def test_the_one_retry_is_the_only_one():
    answer, nse = fetch(TimeoutError(), Reply(502, "", b""), zipped(GOOD))
    assert answer.outcome == "failed"
    assert "timed out, then HTTP 502" in answer.detail
    assert len(nse.asked) == 2


def test_a_dropped_connection_is_not_retried():
    answer, nse = fetch(ConnectionResetError("reset by peer"), zipped(GOOD))
    assert answer.outcome == "failed"
    assert "reset by peer" in answer.detail
    assert len(nse.asked) == 1


def test_a_refusal_on_the_retry_is_still_a_refusal():
    answer, _ = fetch(TimeoutError(), Reply(403, "", b""))
    assert answer.outcome == "refused"


@pytest.mark.parametrize(
    "reply",
    [
        Reply(200, "application/zip", zipped(GOOD).body[:-40]),
        Reply(200, "application/zip", b""),
        zipped(GOOD, name="readme.txt"),
        Reply(400, "", b""),
    ],
)
def test_an_unusable_answer_is_failed(reply):
    assert fetch(reply)[0].outcome == "failed"


def test_requests_start_at_least_three_seconds_after_the_last_ended():
    nse = FakeNse({MON: [Reply(503, "", b""), zipped(GOOD)], TUE: NOT_FOUND})
    client = nse.client()
    client.fetch(MON)
    client.fetch(TUE)
    assert nse.started == [0.0, 3.5, 7.0]
