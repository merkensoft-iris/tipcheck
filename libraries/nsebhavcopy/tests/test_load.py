"""The raw files, the source rows and the bars, over a fake NSE."""

from __future__ import annotations

import hashlib
import shutil
from datetime import date, datetime, timedelta

import pytest

from bhavtest import ALPHA, BETA, MON, NOT_FOUND, TUE, WED, Clock, FakeNse, bhav, row, zipped
from nsebhavcopy import Reply, load_range
from nsebhavcopy.load import IST
from tipcheckstore import connect


def day_file(day, close=105, *more):
    return bhav(row(day, ALPHA, "ALPHA", ohlc=(100, 110, 95, close)), *more)


def run(store, tmp_path, nse, first, last=None, **kwargs):
    kwargs.setdefault("now", Clock())
    return list(load_range(store, tmp_path, first, last or first, nse.client(), **kwargs))


def series(store, isin=ALPHA):
    return store.execute(
        "SELECT * FROM price_series WHERE instrument_key = ?", (f"NSE_EQ|{isin}",)
    ).fetchone()


def closes(store, isin=ALPHA):
    return {
        r["session_date"]: r["close"]
        for r in store.execute(
            "SELECT session_date, close FROM price_bar JOIN price_series USING (series_id)"
            " WHERE instrument_key = ?",
            (f"NSE_EQ|{isin}",),
        )
    }


def sources(store):
    return [
        (r["locator"], r["outcome"])
        for r in store.execute("SELECT locator, outcome FROM source ORDER BY source_id")
    ]


def raw(tmp_path):
    return tmp_path / "raw" / "nse" / "bhavcopy"


def dump(store):
    return list(store.iterdump())


def test_a_session_is_kept_raw_and_loaded(store, tmp_path):
    data = day_file(MON)
    (out,) = run(store, tmp_path, FakeNse({MON: zipped(data)}), MON)

    assert (out.outcome, out.bars) == ("content", 1)
    assert (raw(tmp_path) / "2026-09-07.csv").read_bytes() == data
    source = store.execute("SELECT * FROM source").fetchone()
    assert source["kind"] == "nse_bhavcopy"
    assert source["locator"] == "nse/bhavcopy/2026-09-07.csv"
    assert source["sha256"] == hashlib.sha256(data).hexdigest()
    assert source["fetched_at"].endswith("+05:30")
    held = series(store)
    assert (held["vendor"], held["adjustment"], held["interval"]) == ("nse_bhavcopy", "raw", "day")
    assert (held["first_date"], held["last_date"]) == ("2026-09-07", "2026-09-07")
    assert closes(store) == {"2026-09-07": 105}


def test_the_same_run_again_asks_nothing_and_writes_nothing(store, tmp_path):
    nse = FakeNse({MON: zipped(day_file(MON))})
    run(store, tmp_path, nse, MON)
    before = dump(store)
    (out,) = run(store, tmp_path, nse, MON)
    assert out.outcome == "held"
    assert len(nse.asked) == 1
    assert dump(store) == before


def test_a_series_grows_in_any_order(store, tmp_path):
    nse = FakeNse({d: zipped(day_file(d)) for d in (MON, TUE, WED)})
    spans = []
    for day in (TUE, WED, MON):
        run(store, tmp_path, nse, day)
        spans.append((series(store)["first_date"], series(store)["last_date"]))
    assert spans == [
        ("2026-09-08", "2026-09-08"),
        ("2026-09-08", "2026-09-09"),
        ("2026-09-07", "2026-09-09"),
    ]
    assert store.execute("SELECT count(*) FROM price_series").fetchone()[0] == 1


def test_an_absent_day_has_no_bars_and_is_asked_again_until_it_is_settled(store, tmp_path):
    nse = FakeNse({})
    soon, later = Clock(), Clock(datetime(2026, 9, 20, 20, 0, tzinfo=IST))
    for clock in (soon, soon, later, later):
        (out,) = run(store, tmp_path, nse, MON, now=clock)
        assert out.outcome == "absent"
    assert len(nse.asked) == 3  # the last run knew
    assert sources(store) == [("nse/bhavcopy/2026-09-07.csv", "absent")] * 2  # found, then settled
    assert store.execute("SELECT count(*) FROM price_bar").fetchone()[0] == 0
    assert not raw(tmp_path).exists()


def test_a_file_published_after_an_absent_answer_is_loaded(store, tmp_path):
    nse = FakeNse({MON: [NOT_FOUND, zipped(day_file(MON))]})
    run(store, tmp_path, nse, MON)
    (out,) = run(store, tmp_path, nse, MON)
    assert out.outcome == "content"


def test_a_refusal_stops_the_run_and_is_recorded(store, tmp_path):
    nse = FakeNse({MON: zipped(day_file(MON)), TUE: Reply(403, "text/html", b"<h1>Denied</h1>")})
    outs = run(store, tmp_path, nse, MON, WED)
    assert [o.outcome for o in outs] == ["content", "refused"]
    assert len(nse.asked) == 2
    assert sources(store)[-1] == ("nse/bhavcopy/2026-09-08.csv", "refused")
    assert "Denied" in store.execute("SELECT detail FROM source").fetchall()[-1]["detail"]


def test_no_answer_stops_the_run_too(store, tmp_path):
    nse = FakeNse({MON: TimeoutError(), TUE: zipped(day_file(TUE))})
    outs = run(store, tmp_path, nse, MON, TUE)
    assert [o.outcome for o in outs] == ["failed"]
    assert sources(store) == [("nse/bhavcopy/2026-09-07.csv", "failed")]


def test_a_file_dated_another_day_is_a_failure_and_the_run_goes_on(store, tmp_path):
    nse = FakeNse({MON: zipped(day_file(MON)), TUE: zipped(day_file(MON)), WED: zipped(day_file(WED))})  # fmt: skip
    outs = run(store, tmp_path, nse, MON, WED)
    assert [o.outcome for o in outs] == ["content", "failed", "content"]
    assert set(closes(store)) == {"2026-09-07", "2026-09-09"}
    assert not (raw(tmp_path) / "2026-09-08.csv").exists()
    before = dump(store)
    run(store, tmp_path, nse, MON, WED)
    assert dump(store) == before


def test_a_corrected_file_is_kept_beside_the_first_and_the_bars_follow_it(store, tmp_path):
    first = day_file(MON, 105, row(MON, BETA, "BETA"))
    second = day_file(MON, 107)  # ALPHA's close corrected, BETA withdrawn
    nse = FakeNse({MON: [zipped(first), zipped(second)], TUE: zipped(day_file(TUE))})
    run(store, tmp_path, nse, MON, TUE)
    earlier = series(store)["fetched_at"]

    (out,) = run(store, tmp_path, nse, MON, refetch=True, now=Clock(datetime(2026, 9, 10, tzinfo=IST)))
    assert out.outcome == "content"
    files = sorted(raw(tmp_path).glob("2026-09-07*"))
    assert [f.read_bytes() for f in files] == [second, first]  # ".corrected-…" sorts before ".csv"
    assert closes(store) == {"2026-09-07": 107, "2026-09-08": 105}
    assert series(store)["fetched_at"] > earlier  # so a check that read the bars sees a new digest
    assert closes(store, BETA) == {}
    assert series(store, BETA)["first_date"] is None

    before = dump(store)
    (out,) = run(store, tmp_path, nse, MON, refetch=True)
    assert out.outcome == "unchanged"
    assert dump(store) == before

    # A new store built from the raw folder alone ends on the same bars, without asking NSE.
    rebuilt, silent = connect(tmp_path / "rebuilt.sqlite"), FakeNse({})
    run(rebuilt, tmp_path, silent, MON, TUE)
    assert silent.asked == []
    assert closes(rebuilt) == closes(store)
    assert closes(rebuilt, BETA) == {}


def test_a_correction_moves_only_the_series_it_changed(store, tmp_path):
    beta = row(MON, BETA, "BETA")
    nse = FakeNse({MON: [zipped(day_file(MON, 105, beta)), zipped(day_file(MON, 107, beta))]})
    run(store, tmp_path, nse, MON)
    before = tuple(series(store, BETA))
    run(store, tmp_path, nse, MON, refetch=True, now=Clock(datetime(2026, 9, 10, tzinfo=IST)))
    assert tuple(series(store, BETA)) == before


def test_a_run_that_died_before_the_commit_is_finished_from_the_disk(store, tmp_path, monkeypatch):
    import nsebhavcopy.load as load

    nse = FakeNse({MON: zipped(day_file(MON))})
    with monkeypatch.context() as patch:
        patch.setattr(load, "_write_bars", lambda *a: (_ for _ in ()).throw(RuntimeError("died")))
        with pytest.raises(RuntimeError):
            run(store, tmp_path, nse, MON)
    assert (raw(tmp_path) / "2026-09-07.csv").exists()
    assert sources(store) == []  # the source row went with its bars

    (out,) = run(store, tmp_path, nse, MON)
    assert out.outcome == "content"
    assert len(nse.asked) == 1
    assert closes(store) == {"2026-09-07": 105}


def test_other_vendors_series_are_left_alone(store, tmp_path):
    with store:
        store.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at)"
            " VALUES (?, 'upstox', 'vendor_adjusted', '2026-09-01T00:00:00+05:30')",
            (f"NSE_EQ|{ALPHA}",),
        )
        store.execute("INSERT INTO price_bar VALUES (1, '2026-09-07', 1, 1, 1, 1, 1)")
    run(store, tmp_path, FakeNse({MON: zipped(day_file(MON))}), MON)
    assert store.execute("SELECT close FROM price_bar WHERE series_id = 1").fetchone()[0] == 1
    assert store.execute("SELECT count(*) FROM price_series").fetchone()[0] == 2


@pytest.mark.parametrize(
    "first, last, words",
    [
        (date(2024, 7, 5), MON, "older bhavcopy layout"),
        (TUE, MON, "after the to date"),
        (MON, WED + timedelta(days=1), "not happened yet"),
    ],
)
def test_dates_it_cannot_serve_are_refused_before_any_request(store, tmp_path, first, last, words):
    nse = FakeNse({})
    with pytest.raises(ValueError, match=words):
        run(store, tmp_path, nse, first, last)
    assert nse.asked == []
