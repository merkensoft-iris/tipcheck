"""The evidence pack: its lines checked against its header before anything is written, loaded with
its version and date, and the line each card shows — results quality's, shareholding's and the
balance sheet's chosen by what they found."""

from __future__ import annotations

import hashlib
import json

import pytest

from storetest import SEED_DIR
from tipcheckstore import connect, evidence, read, save, schema_meta
from tipcheckstore.loadseed import load_seed

pytestmark = pytest.mark.skipif(not SEED_DIR.exists(), reason=f"the committed seed pack is not at {SEED_DIR}")


@pytest.fixture
def empty(tmp_path):
    return connect(tmp_path / "tipcheck.sqlite")


def test_the_dec_2026_pack_is_the_seeds_lines_dated(empty):
    pack = evidence.read_pack(SEED_DIR)
    assert (pack.version, pack.dated, len(pack.lines)) == ("dec-2026", "2026-12-14", 35)
    assert evidence.load_pack(empty, pack) is True
    assert schema_meta(empty, "evidence_pack") == "dec-2026"
    assert schema_meta(empty, "evidence_pack_dated") == "2026-12-14"
    line = read.evidence_line(empty, "rq-two-signs")
    assert (line["n"], line["study_id"], line["source_ref"]) == (
        355, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:33")
    # Every card's line says how many cases stand behind it.
    assert empty.execute(
        f"SELECT count(*) FROM evidence WHERE n IS NULL AND check_id IN ({','.join('?' * len(read.CARDS))})",
        read.CARDS).fetchone()[0] == 0


def test_loading_it_again_changes_nothing(empty):
    pack = evidence.read_pack(SEED_DIR)
    evidence.load_pack(empty, pack)
    assert evidence.load_pack(empty, pack) is False


def test_lines_that_are_not_the_headers_are_refused_before_anything_is_written(empty, tmp_path):
    lines = tmp_path / "lines"
    lines.mkdir()
    text = (SEED_DIR / "evidence.csv").read_text(encoding="utf-8")
    (lines / "evidence.csv").write_text(text.replace("26% of the time", "62% of the time"), encoding="utf-8")
    with pytest.raises(evidence.EvidencePackError, match="sha256"):
        evidence.read_pack(lines)
    with pytest.raises(evidence.EvidencePackError, match="are not in"):
        evidence.read_pack(tmp_path / "nowhere")
    assert empty.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0


def test_a_card_line_without_its_sample_size_is_refused(tmp_path, monkeypatch):
    lines = tmp_path / "lines"
    lines.mkdir()
    text = (SEED_DIR / "evidence.csv").read_text(encoding="utf-8")
    text = text.replace(",0.26,355,0.36,", ",0.26,,0.36,")
    (lines / "evidence.csv").write_bytes(text.encode("utf-8"))
    header = json.loads(evidence.header_path().read_text())
    header["lines"]["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    fake = tmp_path / "evidence-dec-2026.json"
    fake.write_text(json.dumps(header))
    monkeypatch.setattr(evidence, "header_path", lambda version="dec-2026": fake)
    with pytest.raises(evidence.EvidencePackError, match="'rq-two-signs' has no n"):
        evidence.read_pack(lines)


def _latest(code, signs=None, status="ok", reason=None):
    measures = {}
    if signs is not None:
        measures["signs_against"] = {"value": signs, "status": "ok", "reason": None}
    return {"result": {"code": code, "status": status, "reason": reason}, "measures": measures}


@pytest.mark.parametrize("latest, line, against", [
    (_latest("up", 0), "rq-no-signs", None),
    (_latest("up", 1), "rq-one-sign", "rq-no-signs"),
    (_latest("up", 3), "rq-two-signs", "rq-no-signs"),
])
def test_results_quality_shows_the_line_for_its_finding(empty, latest, line, against):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.results_quality_meant_before(empty, latest)
    assert shown["line"]["evidence_id"] == line
    assert (shown["against"]["evidence_id"] if shown["against"] else None) == against
    assert shown["none_because"] is None
    assert shown["pack"] == {"version": "dec-2026", "dated": "2026-12-14"}


@pytest.mark.parametrize("latest, words", [
    (_latest("down", 2), "only on quarters whose profit rose; this one fell"),
    (_latest("flat", 0), "this one stayed about the same"),
    (_latest(None, status="not_in_filing", reason="half-year"), "the latest quarter is not judged"),
    (_latest("up"), "the signs underneath are not known for this quarter"),
    (None, "there is no quarter to read"),
])
def test_results_quality_says_why_no_line_applies(empty, latest, words):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.results_quality_meant_before(empty, latest)
    assert shown["line"] is None and words in shown["none_because"]


@pytest.mark.parametrize("sector, line, against", [
    (dict(status="ok", text="with the results"), "pr-sector-with", "pr-base-rate"),
    (dict(status="ok", text="against the results"), "pr-sector-against", "pr-base-rate"),
    (dict(status="ok", text="flat"), "pr-base-rate", None),
    (dict(status="not_applicable", text=None), "pr-base-rate", None),
    (None, "pr-base-rate", None),
])
def test_a_reaction_picks_its_line_by_what_the_sector_did_that_day(empty, sector, line, against):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.price_reaction_meant_before(empty, {"measures": {"sector_vs_results": sector} if sector else {}})
    assert shown["line"]["evidence_id"] == line and shown["line"]["n"] > 500
    assert (shown["against"] and shown["against"]["evidence_id"]) == against
    assert read.price_reaction_meant_before(empty, None)["line"]["evidence_id"] == "pr-base-rate"


@pytest.mark.parametrize("pledged, line, n", [
    (87.7, "shp-pledge-heavy", 118),   # NAZARA, Jul-Sep 2026
    (25.0, "shp-pledge-heavy", 118),
    (11.1, "shp-pledge-band", 119),    # PVRINOX, Jul-Sep 2026
    (10.0, "shp-pledge-band", 119),
    (9.9, "shp-promoter-no-signal", 3152),
    (0.0, "shp-promoter-no-signal", 3152),
    (None, "shp-promoter-no-signal", 3152),
])
def test_shareholding_shows_the_line_for_its_pledge(empty, pledged, line, n):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.shareholding_meant_before(empty, pledged)
    assert (shown["line"]["evidence_id"], shown["line"]["n"]) == (line, n)
    assert shown["pack"] == {"version": "dec-2026", "dated": "2026-12-14"}


def test_every_card_carries_its_line(empty):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    report = read.report(empty, 1)
    for card in read.CARDS:
        assert "meant_before" in report[card], card
    assert report["price_reaction"]["meant_before"]["line"]["n"] == 3152
    assert report["breakouts"]["meant_before"]["line"]["evidence_id"] == "bo-held"


def _release(de=None, status="ok", reason=None):
    measures = {} if status is None else {"de": {"value": de, "status": status, "reason": reason}}
    return {"result": {"code": None, "status": "ok", "reason": None}, "measures": measures}


def test_the_balance_sheet_shows_the_line_for_its_finding(empty):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.balance_sheet_meant_before(empty, _release(0.02))
    assert (shown["line"]["evidence_id"], shown["line"]["n"]) == ("bs-de", 3152)
    assert shown["against"] is None and shown["none_because"] is None
    assert shown["pack"] == {"version": "dec-2026", "dated": "2026-12-14"}


@pytest.mark.parametrize("latest, words", [
    (_release(status="not_applicable", reason="a bank's balance sheet is not read this way"),
     "borrowings over equity is not known for the latest release: a bank's balance sheet is not read this way"),
    (_release(status="not_in_filing", reason="the balance sheet states no borrowings line"), "no borrowings line"),
    (_release(status=None), "it was not measured"),
    (None, "there is no release to read"),
])
def test_the_balance_sheet_says_why_no_line_applies(empty, latest, words):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.balance_sheet_meant_before(empty, latest)
    assert shown["line"] is None and words in shown["none_because"]


def _risks(pledged=None, stages=None):
    measures = {}
    if pledged is not None:
        measures["encumbered_pct_of_promoter"] = {"value": pledged, "text": None, "status": "ok", "reason": None}
    if stages is not None:
        measures["surveillance"] = {"value": None, "text": stages, "status": "ok", "reason": None}
    return {"result": {"code": None, "status": "ok", "reason": None}, "measures": measures}


@pytest.mark.parametrize("risks, latest, line", [
    (_risks(87.7), _latest("flagged"), "news-bad-item"),        # a bad item before the results comes first
    (_risks(87.7, "none"), _latest("nothing flagged"), "shp-pledge-heavy"),
    (_risks(11.1, "long-term ASM stage 2"), None, "shp-pledge-band"),   # a banded pledge before a stage
    (_risks(0.0, "GSM stage 1"), _latest("flagged"), "news-bad-item"),  # a bad item before a stage
    (_risks(0.0, "none"), _latest("nothing flagged"), "news-bad-item"),
    (_risks(0.0, "none"), _latest(None, status="unavailable"), "news-coverage"),
    (None, None, "news-bad-item"),                              # not run here: the card's plain line
])
def test_risks_and_news_shows_the_line_for_its_finding(empty, risks, latest, line):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.risks_news_meant_before(empty, risks, latest)
    assert shown["line"]["evidence_id"] == line and shown["line"]["n"] is not None


def test_risks_and_news_says_no_study_measured_a_surveillance_stage(empty):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.risks_news_meant_before(empty, _risks(0.0, "GSM stage 1"), _latest("nothing flagged"))
    assert shown["line"] is None and "surveillance lists" in shown["none_because"]
    shown = read.risks_news_meant_before(empty, _risks(5.0, "GSM stage 1"), None)
    assert shown["line"] is None and "surveillance lists" in shown["none_because"]


def test_risks_and_news_says_no_study_measured_a_pledge_below_ten_percent(empty):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    for latest in (_latest("nothing flagged"), _latest(None, status="unavailable")):
        shown = read.risks_news_meant_before(empty, _risks(5.0, "none"), latest)
        assert shown["line"] is None and "from 10%" in shown["none_because"]


def test_an_older_releases_news_window_is_not_read_as_the_newest_ones(tmp_path):
    """NAZARA's imported window for Jul-Sep 2026 is flagged; a newer Oct-Dec 2026 filing whose window
    the check left unwritten makes that the newest release, so the bad-item line does not apply."""
    conn = connect(tmp_path / "tipcheck.sqlite")
    load_seed(conn, SEED_DIR)
    nazara = read.find_company(conn, "NAZARA")[0]["company_id"]
    card = read.card_risks_news(conn, nazara)
    assert card["newest_release"] == {"subject": "release/2026-09-30/C", "period_end": "2026-09-30"}
    assert card["flags"][-1]["result"]["code"] == "flagged"
    assert card["meant_before"]["line"]["evidence_id"] == "news-bad-item"

    with conn:
        source = conn.execute(
            "INSERT INTO source (kind, locator, fetched_at) VALUES ('nse_results_xbrl', 'NAZARA-2026-12-31.xml', ?)",
            ("2027-02-10T00:00:00+05:30",),
        ).lastrowid
        conn.execute(
            "INSERT INTO filing (company_id, kind, period_end, period_months, basis, broadcast_at, source_id)"
            " VALUES (?, 'results', '2026-12-31', 3, 'C', '2027-02-09T22:00:00+05:30', ?)",
            (nazara, source),
        )
        conn.execute("INSERT INTO check_def (check_id, version, title, card_order) VALUES"
                     " ('risks_news', '1.0.0', 'Risks and news', 8)")
        conn.execute("INSERT OR IGNORE INTO measure_def (name, label, unit, check_id) VALUES"
                     " ('surveillance', 'NSE surveillance stages', 'text', 'risks_news')")
    save.save_run(
        conn,
        save.RunSpec(nazara, "risks_news", "1.0.0", "app", "2027-02-10T00:00:00+05:30", status="partial",
                     reason="not written: 1 release since 22 Sep 2026 whose news window the feed does not cover"),
        [save.Answer(nazara, "risks_news", "company", measures=[
            save.Measure("encumbered_pct_of_promoter", 0.0), save.Measure("surveillance", text="none")])],
    )
    card = read.card_risks_news(conn, nazara)
    assert card["newest_release"] == {"subject": "release/2026-12-31/C", "period_end": "2026-12-31"}
    assert card["flags"][-1]["result"]["subject"] == "release/2026-09-30/C"
    assert card["meant_before"]["line"]["evidence_id"] == "news-coverage"


def _valued(pe=None, status="ok", reason=None, result_status="ok", result_reason=None):
    measures = {} if status is None else {"pe": {"value": pe, "status": status, "reason": reason}}
    return {"result": {"code": None, "status": result_status, "reason": result_reason}, "measures": measures}


def test_the_valuation_shows_the_line_for_its_finding(empty):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.valuation_meant_before(empty, _valued(134.4))
    assert (shown["line"]["evidence_id"], shown["line"]["n"]) == ("val-pe", 3152)
    assert shown["against"] is None and shown["none_because"] is None


@pytest.mark.parametrize("latest, words", [
    (_valued(status="not_applicable", reason="a loss over the trailing twelve months"),
     "the latest release has no P/E: a loss over the trailing twelve months"),
    (_valued(status=None, result_status="held_back", result_reason="the share count cannot be checked"),
     "the latest release has no P/E: the share count cannot be checked"),
    (_valued(status=None), "it was not measured"),
    (None, "there is no release to value"),
])
def test_the_valuation_says_why_no_line_applies(empty, latest, words):
    evidence.load_pack(empty, evidence.read_pack(SEED_DIR))
    shown = read.valuation_meant_before(empty, latest)
    assert shown["line"] is None and words in shown["none_because"]
