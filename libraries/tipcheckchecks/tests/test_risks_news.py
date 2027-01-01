"""Risks and news, live: step 6's pledges, NSE's surveillance file, the announcements feed, each
release's news window, and that nothing is asked of NSE but its public archive files."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from datetime import datetime
from pathlib import Path

from checkstest import NOW, Got, Refused, company, evening, needs_seed, working_hours
from checkstest import data_dir, no_network, nse, seeded_template, store  # noqa: F401  (pytest fixtures)
from tipcheckchecks import announcements, nsearchive, registered, run_checks, surveillance
from tipcheckchecks.runner import Finished
from tipcheckchecks.announcements import IST
from tipcheckchecks.checks.risks_news import VERSION, Sessions, window
from tipcheckstore import read

pytestmark = needs_seed

FIXTURES = Path(__file__).parent / "fixtures" / "nse"
REG1 = "REG1_IND291226.csv"  # NOW is 29 Dec 2026 at 22:00, after that evening's file is out
FEED = "Online_announcements.xml"


def _files(nse, feed="Online_announcements.20261229.xml"):
    nse.answers.update({
        REG1: Got((FIXTURES / REG1).read_bytes()),
        "EQUITY_L.csv": Got((FIXTURES / "EQUITY_L.csv").read_bytes()),
        FEED: Got((FIXTURES / feed).read_bytes()),
    })
    return nse


def _run(store, data_dir, nse, symbol="NAZARA", **kw):
    kw.setdefault("clock", evening)
    return run_checks(store, company(store, symbol), data_dir, checks=[registered()["risks_news"]],
                      now=lambda: NOW, nse=nse, nse_cli=nse, **kw)


def _answer(store, company_id, subject):
    return next((a for a in read.answers(store, company_id, "risks_news") if a["result"]["subject"] == subject), None)


def _step(progress):
    (step,) = progress.snapshot()["steps"]
    return step


def test_it_asks_only_for_the_three_public_archive_files(store, data_dir, nse):
    _run(store, data_dir, _files(nse))
    assert nse.urls == [
        "https://nsearchives.nseindia.com/content/cm/REG1_IND291226.csv",
        "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
        "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
    ]
    assert all(nsearchive.archive_file_ok(url) and "/api/" not in url for url in nse.urls)  # never NSE's /api/
    assert not nsearchive.archive_file_ok("https://www.nseindia.com/api/corporate-announcements?index=equities")
    assert not nsearchive.archive_file_ok("https://nsearchives.nseindia.com/content/cm/REG1_IND291226.csv?x=1")
    assert (data_dir / "raw/nse/reg1-ind/REG1_IND291226.csv").is_file()
    assert (data_dir / "raw/nse/equity-list/EQUITY_L.2026-12-29.csv").is_file()
    assert (data_dir / "raw/nse/announcements/Online_announcements.20261229T220000.xml").is_file()

    nse.urls.clear()
    _run(store, data_dir, nse)
    # What is held is not asked for again; the feed, which holds only the latest, always is.
    assert nse.urls == ["https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml"]


def test_the_risks_now_are_step_6s_pledge_and_the_surveillance_file(store, data_dir, nse):
    progress = _run(store, data_dir, _files(nse))
    nazara = company(store, "NAZARA")
    risks = _answer(store, nazara, "company")
    result, measures = risks["result"], risks["measures"]
    assert (result["version"], result["code"], result["status"]) == (VERSION, "flagged", "ok")
    # Step 6 over the 30 Sep 2026 filing: 114,699,640 of the promoters' 130,727,212 shares.
    assert round(measures["encumbered_pct_of_promoter"]["value"], 2) == 87.74
    assert measures["pledge_as_of"]["text"] == "2026-09-30"
    assert measures["surveillance"]["text"] == "none"
    assert measures["surveillance_as_of"]["text"] == "2026-12-29"
    assert "Pledged: 87.7% of the promoters' shares (30 Sep 2026 filing)." in _step(progress)["said"]

    run = read.latest_run(store, nazara, "risks_news")
    assert (run["origin"], run["version"], run["study_id"]) == ("app", VERSION, None)
    inputs = {(r["kind"], r["source_kind"]) for r in read.lineage(store, result["result_id"])}
    assert ("source", nsearchive.REG1_KIND) in inputs and ("filing", "nse_shp_xbrl") in {
        (r["kind"], r["source_kind"]) for r in read.lineage(store, result["result_id"]) if r["kind"] == "filing"}


def test_a_surveillance_stage_flags_the_company(store, data_dir, nse):
    _run(store, data_dir, _files(nse), symbol="PVRINOX")
    pvr = company(store, "PVRINOX")
    measures = _answer(store, pvr, "company")["measures"]
    assert measures["surveillance"]["text"] == "long-term ASM stage 4"
    card = read.card_risks_news(store, pvr)
    # Its 11.1% pledge is in the study's 10-25% band, and the card's line comes from that first.
    assert card["risks"]["result"]["code"] == "flagged"
    assert card["meant_before"]["line"]["evidence_id"] == "shp-pledge-band"
    assert card["meant_before"]["line"]["n"] == 119


def test_releases_before_22_sep_2026_have_no_news_archive(store, data_dir, nse):
    progress = _run(store, data_dir, _files(nse))
    nazara = company(store, "NAZARA")
    early = _answer(store, nazara, "release/2026-06-30/C")["result"]
    assert (early["status"], early["code"]) == ("unavailable", None)
    assert early["reason"] == "no news archive before 22 Sep 2026: this release's window starts 2026-07-20"
    assert "News: 1 of 23 releases since 2018 read; 22 with no news archive (before 22 Sep 2026)." in _step(progress)["said"]


def test_a_bad_item_in_the_window_flags_the_release(store, data_dir, nse):
    _run(store, data_dir, _files(nse))
    nazara = company(store, "NAZARA")
    answer = _answer(store, nazara, "release/2026-09-30/C")
    result, measures = answer["result"], answer["measures"]
    # The CFO's and a director's exits on 12-13 Oct, from the studies' import, are in 12-26 Oct.
    assert (result["version"], result["code"]) == (VERSION, "flagged")
    assert (measures["window_from"]["text"], measures["window_to"]["text"]) == ("2026-10-12", "2026-10-26")
    assert measures["categories"]["text"] == "management exit: CEO/MD/CFO; management exit: other director/KMP"
    assert measures["news_items"]["value"] == 3 and measures["coverage"]["text"] == "partial"
    assert measures["deal_coverage"]["status"] == "not_computed"
    assert measures["window_basis"]["text"].startswith("weekdays: no day bars held reach this window")
    # The study's answer moved into the trail, as a new check version does.
    kept = store.execute("SELECT why, version FROM result_superseded WHERE result_id = ?",
                         (result["result_id"],)).fetchone()
    assert tuple(kept) == ("check_version", "study:results-reaction-18-v4-forward")
    assert read.card_risks_news(store, nazara)["meant_before"]["line"]["evidence_id"] == "news-bad-item"


def test_a_window_the_feed_does_not_cover_is_not_written(store, data_dir, nse):
    progress = _run(store, data_dir, _files(nse), symbol="PVRINOX")
    pvr = company(store, "PVRINOX")
    kept = _answer(store, pvr, "release/2026-09-30/C")["result"]
    assert kept["version"].startswith("study:") and kept["code"] == "nothing flagged"  # the study's, as it was
    step = _step(progress)
    assert step["state"] == "partial"
    assert "not written: 1 release since 22 Sep 2026 whose news window the announcements held do not cover" in step["reason"]


PVR_CFO_EXIT = (b"<item><title>PVR INOX Limited</title>"
                b"<link>https://nsearchives.nseindia.com/corporate/PVRINOX_13102026190000_Resignation.pdf</link>"
                b"<description>PVR INOX Limited has informed the Exchange regarding Resignation of Mr. N. Rao as"
                b" Chief Financial Officer of the company. |SUBJECT: Resignation</description>"
                b"<pubDate>13-Oct-2026 19:00:00</pubDate></item>")
"""Made up for the tests: a CFO's exit at PVR INOX on Tuesday 13 Oct, the 11th weekday before its
Sep-2026 results (Wednesday 28 Oct) and the 10th session when one weekday in between is a holiday."""


def _held_copy(store, data_dir, *extra: bytes):
    """A copy of the feed fetched on 30 Oct 2026 reaching back to 1 Oct, with nothing of PVR INOX's in
    it but `extra`."""
    copy = "raw/nse/announcements/Online_announcements.20261030T200000.xml"
    (data_dir / copy).parent.mkdir(parents=True)
    body = (FIXTURES / "Online_announcements.20260921.xml").read_bytes().replace(b"21-Sep-2026", b"01-Oct-2026")
    body = body.replace(b"Mon, 21 Sep 2026 18:36:14", b"Fri, 30 Oct 2026 19:55:00")  # built just before the fetch
    body = body.replace(b"</channel>", b"".join(extra) + b"</channel>")
    (data_dir / copy).write_bytes(body)
    with store:
        store.execute("INSERT INTO source (kind, locator, sha256, fetched_at, outcome) VALUES (?,?,?,?,?)",
                      (nsearchive.ANNOUNCEMENTS_KIND, copy, "x", "2026-10-30T20:00:00+05:30", "content"))


def _nifty_bars(store, *holidays, key="NSE_INDEX|Nifty 50", first=date(2026, 9, 1), last=date(2026, 10, 30)):
    with store:
        series = store.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, first_date, last_date, fetched_at)"
            " VALUES (?, 'upstox', 'vendor_adjusted', ?, ?, '2026-10-31T18:00:00+05:30')",
            (key, first.isoformat(), last.isoformat())).lastrowid
        store.executemany("INSERT INTO price_bar (series_id, session_date, close) VALUES (?,?,?)",
                          [(series, d.isoformat(), 100.0) for d in _weekdays(first, last, *holidays)])


def test_a_window_the_copies_held_cover_reads_nothing_flagged(store, data_dir, nse):
    _held_copy(store, data_dir)
    _nifty_bars(store)
    _run(store, data_dir, _files(nse), symbol="PVRINOX")
    answer = _answer(store, company(store, "PVRINOX"), "release/2026-09-30/C")
    assert (answer["result"]["version"], answer["result"]["code"]) == (VERSION, "nothing flagged")
    assert answer["measures"]["coverage"]["text"] == "full" and answer["measures"]["news_items"]["value"] == 0
    assert answer["measures"]["window_basis"]["text"] == "NSE sessions, from the day bars held for NSE_INDEX|Nifty 50"


def test_without_day_prices_a_covered_window_is_not_written_clear(store, data_dir, nse):
    # Counted as weekdays, PVR INOX's window is 14-28 Oct, and the CFO's exit on 13 Oct falls outside it.
    _held_copy(store, data_dir, PVR_CFO_EXIT)
    progress = _run(store, data_dir, _files(nse), symbol="PVRINOX")
    pvr = company(store, "PVRINOX")
    kept = _answer(store, pvr, "release/2026-09-30/C")["result"]
    assert kept["version"].startswith("study:")  # not overwritten with a clear read of the wrong days
    step = _step(progress)
    assert step["state"] == "partial"
    assert ("not written: 1 release since 22 Sep 2026 with nothing flagged but no day prices held for its "
            "window, so its sessions could not be counted") in step["reason"]
    # Once NSE's sessions are held, with a holiday on 20 Oct, the window reaches 13 Oct and flags the exit.
    _nifty_bars(store, date(2026, 10, 20))
    _run(store, data_dir, _files(nse), symbol="PVRINOX")
    answer = _answer(store, pvr, "release/2026-09-30/C")
    assert (answer["result"]["version"], answer["result"]["code"]) == (VERSION, "flagged")
    assert answer["measures"]["window_from"]["text"] == "2026-10-13"
    assert answer["measures"]["categories"]["text"] == "management exit: CEO/MD/CFO"


def test_without_day_prices_a_bad_item_in_the_weekday_window_still_flags(store, data_dir, nse):
    _held_copy(store, data_dir, PVR_CFO_EXIT.replace(b"13-Oct-2026", b"15-Oct-2026").replace(b"13102026", b"15102026"))
    _run(store, data_dir, _files(nse), symbol="PVRINOX")
    answer = _answer(store, company(store, "PVRINOX"), "release/2026-09-30/C")
    assert (answer["result"]["version"], answer["result"]["code"]) == (VERSION, "flagged")
    assert answer["measures"]["window_basis"]["text"].startswith("weekdays:")


def test_the_feeds_items_for_the_company_are_kept_once(store, data_dir, nse):
    _run(store, data_dir, _files(nse))
    nazara = company(store, "NAZARA")
    rows = store.execute("SELECT published_at, subject, title, categories FROM news_item WHERE company_id = ?"
                         " AND published_at > '2026-12-01' ORDER BY published_at", (nazara,)).fetchall()
    # By the symbol in the attachment's name, and by its name as NSE lists it; PVR INOX's is not its.
    assert [(r["published_at"], json.loads(r["categories"])) for r in rows] == [
        ("2026-12-28T18:30:00+05:30", ["management exit: CEO/MD/CFO"]),
        ("2026-12-28T19:00:00+05:30", ["management exit: other director/KMP"]),
        ("2026-12-29T10:00:00+05:30", []),
    ]
    assert rows[0]["title"].startswith("Nazara Technologies Limited has informed the Exchange regarding Resignation")
    assert rows[0]["subject"] == "Resignation"
    _run(store, data_dir, nse)
    assert store.execute("SELECT count(*) FROM news_item WHERE company_id = ?", (nazara,)).fetchone()[0] == 3 + 3


def test_in_the_quiet_hours_nothing_is_asked(store, data_dir, nse):
    progress = _run(store, data_dir, _files(nse), clock=working_hours)
    assert nse.urls == []
    step = _step(progress)
    assert step["state"] == "partial" and step["reason"].count("08:00-16:30 IST on a weekday") == 1
    assert step["reason"].startswith("NSE's archive was not asked (08:00-16:30 IST on a weekday")
    risks = _answer(store, company(store, "NAZARA"), "company")
    measures = risks["measures"]
    assert measures["surveillance"]["status"] == "unavailable"
    assert "none fetched: 08:00-16:30 IST" in measures["surveillance"]["reason"]
    assert risks["result"]["code"] == "flagged"  # the pledge is known, and flags it on its own
    assert measures["encumbered_pct_of_promoter"]["status"] == "ok"  # the store's own filings need no fetch


def test_nses_refusal_stops_every_fetch(store, data_dir, nse):
    _files(nse).answers[REG1] = Refused("http 403")
    progress = _run(store, data_dir, nse)
    assert nse.urls == ["https://nsearchives.nseindia.com/content/cm/REG1_IND291226.csv"]
    assert "NSE refused" in _step(progress)["reason"]
    assert store.execute("SELECT outcome FROM source WHERE kind = ?", (nsearchive.REG1_KIND,)).fetchone()[0] == "refused"


def test_a_refusal_whose_row_cannot_be_written_still_stops_the_later_checks(store, data_dir, nse, monkeypatch):
    # The store locked by another writer just as NSE refuses: the check raises, with no Finished to hand
    # back, and the runner must still know of the refusal so no later check in the run asks NSE.
    _files(nse).answers[REG1] = Refused("http 403")
    record = nsearchive.Session._record

    def locked(self, want, outcome, sha, detail):
        if outcome == "refused":
            raise sqlite3.OperationalError("database is locked")
        return record(self, want, outcome, sha, detail)

    monkeypatch.setattr(nsearchive.Session, "_record", locked)
    seen = {}

    class Later:
        check_id, version, title, card_order, params = "balance_sheet", "test/1", "A later check", 9, "{}"

        def run(self, ctx):
            seen.update(nse=ctx.nse, cli=ctx.nse_cli, missing=ctx.nse_missing)
            return Finished("cant_run", "Looked.", "test")

    progress = run_checks(store, company(store, "NAZARA"), data_dir, checks=[registered()["risks_news"], Later()],
                          now=lambda: NOW, clock=evening, nse=nse, nse_cli=nse)
    assert progress.snapshot()["steps"][0]["state"] == "failed"
    assert (seen["nse"], seen["cli"]) == (None, None)
    assert seen["missing"].startswith("NSE refused a request earlier in this run (http 403")
    assert nse.urls == ["https://nsearchives.nseindia.com/content/cm/REG1_IND291226.csv"]


def test_a_page_where_the_file_should_be_is_a_refusal(store, data_dir, nse):
    _files(nse).answers[REG1] = Got(b"<html><body>Access Denied</body></html>")
    _run(store, data_dir, nse)
    assert len(nse.urls) == 1 and not (data_dir / "raw/nse/reg1-ind/REG1_IND291226.csv").exists()


def test_a_second_run_with_nothing_new_writes_no_answer(store, data_dir, nse):
    _run(store, data_dir, _files(nse))
    step = _step(_run(store, data_dir, nse))
    assert (step["added"], step["overwritten"], step["kept"]) == (0, 0, 0)


# --- the pieces ----------------------------------------------------------------------------------


def _weekdays(first, last, *holidays):
    day, out = first, []
    while day <= last:
        if day.weekday() < 5 and day not in holidays:
            out.append(day)
        day += timedelta(days=1)
    return tuple(out)


HOLIDAY = date(2026, 10, 20)  # a holiday in these made-up bars, inside NAZARA's Sep-2026 window


def test_the_window_counts_nses_sessions_not_weekdays():
    nifty = Sessions(1, "NSE_INDEX|Nifty 50", _weekdays(date(2026, 9, 1), date(2026, 10, 30), HOLIDAY))
    # Ten sessions before Monday 26 Oct, with no session on the 20th, reach back to Friday 9 Oct.
    assert window("2026-10-26T23:46:00+05:30", [nifty]) == (date(2026, 10, 9), date(2026, 10, 26), nifty)
    # A Saturday release: its session is the Monday after, and the window ends on the day itself.
    assert window("2026-10-24T10:00:00+05:30", [nifty])[:2] == (date(2026, 10, 9), date(2026, 10, 24))


def test_without_day_bars_that_reach_the_window_weekdays_stand_in_and_say_so():
    assert window("2026-10-26T23:46:00+05:30") == (date(2026, 10, 12), date(2026, 10, 26), None)
    short = Sessions(1, "NSE_INDEX|Nifty 50", _weekdays(date(2026, 10, 19), date(2026, 10, 30)))
    assert window("2026-10-26T23:46:00+05:30", [short])[2] is None  # bars begin inside the window
    stale = Sessions(1, "NSE_INDEX|Nifty 50", _weekdays(date(2026, 9, 1), date(2026, 10, 16)))
    assert window("2026-10-26T23:46:00+05:30", [stale, short])[2] is None  # neither reaches it


def test_a_release_window_is_counted_from_the_nifty_bars_the_store_holds(store, data_dir, nse):
    with store:
        series = store.execute(
            "INSERT INTO price_series (instrument_key, vendor, adjustment, first_date, last_date, fetched_at)"
            " VALUES ('NSE_INDEX|Nifty 50', 'upstox', 'vendor_adjusted', '2026-09-01', '2026-10-30',"
            " '2026-10-31T18:00:00+05:30')").lastrowid
        store.executemany("INSERT INTO price_bar (series_id, session_date, close) VALUES (?,?,?)",
                          [(series, d.isoformat(), 100.0) for d in _weekdays(date(2026, 9, 1), date(2026, 10, 30), HOLIDAY)])
    _run(store, data_dir, _files(nse))
    measures = _answer(store, company(store, "NAZARA"), "release/2026-09-30/C")["measures"]
    assert measures["window_from"]["text"] == "2026-10-09"
    assert measures["window_basis"]["text"] == "NSE sessions, from the day bars held for NSE_INDEX|Nifty 50"


def test_a_nifty_series_that_stops_short_gives_way_to_niftybees(store, data_dir, nse):
    held = {}
    with store:
        for key, last in (("NSE_INDEX|Nifty 50", date(2026, 10, 16)), ("NSE_EQ|INF204KB14I2", date(2026, 10, 30))):
            held[key] = store.execute(
                "INSERT INTO price_series (instrument_key, vendor, adjustment, first_date, last_date, fetched_at)"
                " VALUES (?, 'upstox', 'vendor_adjusted', '2026-09-01', ?, '2026-10-31T18:00:00+05:30')",
                (key, last.isoformat())).lastrowid
            store.executemany("INSERT INTO price_bar (series_id, session_date, close) VALUES (?,?,?)",
                              [(held[key], d.isoformat(), 100.0) for d in _weekdays(date(2026, 9, 1), last, HOLIDAY)])
    _run(store, data_dir, _files(nse))
    answer = _answer(store, company(store, "NAZARA"), "release/2026-09-30/C")
    assert answer["measures"]["window_from"]["text"] == "2026-10-09"
    assert answer["measures"]["window_basis"]["text"] == "NSE sessions, from the day bars held for NSE_EQ|INF204KB14I2"
    series = [r[0] for r in store.execute("SELECT ref FROM result_input WHERE result_id = ? AND kind = 'series'",
                                          (answer["result"]["result_id"],))]
    assert series == [held["NSE_EQ|INF204KB14I2"]]


def test_the_surveillance_file_is_read_by_column_name():
    body = (FIXTURES / "REG1_IND020926.csv").read_bytes()  # an excerpt of NSE's own file, byte for byte
    tbz = surveillance.read(body, ["TBZ"])
    assert tbz.stages == (("long-term ASM", 2),) and tbz.series == "EQ"
    assert surveillance.read(body, ["AGSTRA"]).stage_words == "GSM stage 0; insolvency resolution stage 0"
    assert surveillance.read(body, ["RELIANCE"]).stage_words == "none"
    assert surveillance.read(body, ["NOSUCH"]) is None
    assert surveillance.read(b"Symbol,Series\nTBZ,EQ\n", ["TBZ"]) == "the file has no column 'GSM'"
    # NSE's file of 31 Dec 2026, in which one filler column had become a named one: read the same.
    latest = (FIXTURES / "REG1_IND311226.csv").read_bytes()
    assert surveillance.read(latest, ["TBZ"]).stage_words == "long-term ASM stage 4"
    assert surveillance.read(latest, ["PVRINOX", "NAZARA"]).symbol == "PVRINOX"
    assert surveillance.read(latest, ["NAZARA"]).stage_words == "none"


def test_a_cell_that_is_not_a_number_or_a_row_cut_short_is_unreadable_not_none():
    header, nazara = (FIXTURES / "REG1_IND311226.csv").read_bytes().split(b"\n")[:2]
    garbled = nazara.replace(b",EQ,100,", b",EQ,II,", 1)  # the GSM cell
    assert surveillance.read(header + b"\n" + garbled + b"\n", ["NAZARA"]) == (
        "NAZARA's row cannot be read: 'GSM' holds 'II', not a number")
    short = b",".join(nazara.split(b",")[:7])  # ends after the long-term ASM cell
    said = surveillance.read(header + b"\n" + short + b"\n", ["NAZARA"])
    assert said == "NAZARA's row cannot be read: the row is cut short before 'Short_Term_Additional_Surveillance_Measure (Short Term ASM)'"


def test_the_feed_is_read_and_each_item_placed_in_ist():
    feed = announcements.parse_feed((FIXTURES / "Online_announcements.20260921.xml").read_bytes())
    items = feed.items
    assert len(items) == 16 and feed.unplaced == 0  # NSE's own feed, trimmed
    assert feed.built == "2026-09-21T18:36:14+05:30"  # its lastBuildDate, "Mon, 21 Sep 2026 18:36:14 +0530"
    first = items[0]
    assert first.published_at == "2026-09-21T18:35:37+05:30" and first.company == "Saraswati Saree Depot Limited"
    assert first.subject == "Trading Window"
    assert announcements.symbol_in_link(first.url) == "SARASWATI"
    assert announcements.parse_feed(b"<html>").startswith("not XML")


def test_what_an_item_is_about_is_the_studys_reading():
    assert announcements.categorize("Resignation", "Nazara Technologies Limited",
                                    "Resignation of Mr X as Chief Financial Officer |SUBJECT: Resignation") == [
        "management exit: CEO/MD/CFO"]
    assert announcements.categorize("Outcome of Board Meeting", "X Limited", "Financial results |SUBJECT: Outcome") == []
    assert announcements.categorize("Disclosure under SEBI Takeover Regulations", "X Limited",
                                    "creation of pledge on shares") == ["pledge / encumbrance"]
    assert "management exit: other director/KMP" not in announcements.BAD


def test_copies_that_meet_cover_one_stretch_and_a_gap_is_left_a_gap():
    def copy(oldest, fetched):
        item = announcements.Item(oldest, "X", "", "", "")
        return announcements.Copy(1, fetched, (item,))
    spans = announcements.coverage([
        copy("2026-10-01T09:00:00+05:30", "2026-10-03T20:00:00+05:30"),
        copy("2026-10-03T12:00:00+05:30", "2026-10-06T20:00:00+05:30"),
        copy("2026-10-09T12:00:00+05:30", "2026-10-10T20:00:00+05:30"),
    ])
    assert spans == [("2026-10-01T09:00:00+05:30", "2026-10-06T20:00:00+05:30"),
                     ("2026-10-09T12:00:00+05:30", "2026-10-10T20:00:00+05:30")]
    day = lambda d, h: datetime(2026, 10, d, h, tzinfo=IST)  # noqa: E731
    assert announcements.covered(spans, day(2, 0), day(5, 23))
    assert not announcements.covered(spans, day(5, 0), day(9, 23))


def test_a_copy_with_an_item_it_cannot_place_in_time_covers_nothing():
    body = (FIXTURES / "Online_announcements.20260921.xml").read_bytes()
    garbled = body.replace(b"<pubDate>21-Sep-2026 18:35:34</pubDate>", b"<pubDate>sometime</pubDate>", 1)
    feed = announcements.parse_feed(garbled)
    assert (len(feed.items), feed.unplaced) == (15, 1)
    copy = announcements.Copy(1, "2026-09-21T18:40:00+05:30", feed.items, feed.built, feed.unplaced)
    assert copy.covers_from is None and announcements.coverage([copy]) == []


def test_a_copy_covers_only_to_when_nse_built_it():
    feed = announcements.parse_feed((FIXTURES / "Online_announcements.20260921.xml").read_bytes())
    # Fetched three hours after NSE built it: the three hours between are not covered.
    late = announcements.Copy(1, "2026-09-21T21:36:14+05:30", feed.items, feed.built, feed.unplaced)
    assert announcements.coverage([late]) == [("2026-09-21T18:18:47+05:30", "2026-09-21T18:36:14+05:30")]
    # Built after it was fetched (a clock ahead of this one): the fetch time bounds it.
    early = announcements.Copy(1, "2026-09-21T18:30:00+05:30", feed.items, feed.built, feed.unplaced)
    assert early.covers_to == "2026-09-21T18:30:00+05:30"


def test_the_check_is_registered_after_results_quality():
    checks = registered()
    assert list(checks)[-1] == "risks_news" and checks["risks_news"].card_order == 8

