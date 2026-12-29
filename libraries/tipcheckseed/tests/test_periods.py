"""Filings whose figures cover another period than a quarter: settled from the list, or refused."""

from __future__ import annotations

import csv
import shutil

import pytest

from seedtest import RECOVERED, STAGED
from tipcheckseed import periods
from tipcheckseed.build import Builder
from tipcheckseed.inputs import Inputs

RELEASE = {
    "symbol": "NAZARA", "period_end": "2025-09-30", "basis": "C",
    "file": "xbrl/NAZARA/INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml",
    "class": "half_year", "dates_from": "2025-04-01", "dates_to": "2025-09-30",
    "evidence": "made up for this test",
}
STORED = {"eps": -0.85, "profit": -339_300_000.0, "revenue": 5_264_600_000.0}


def build(tmp_path, *entries, recovered=RECOVERED):
    path = tmp_path / "period_lengths.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(RELEASE))
        writer.writeheader()
        writer.writerows(entries)
    return Builder(Inputs(STAGED, recovered), period_lengths=path).run()


def release(pack, *, period_end="2025-09-30"):
    """The filing, its facts by (context, concept), and its answers' corrections."""
    filing = next(
        f for f in pack.rows["filing"]
        if (f["company_key"], f["kind"], f["period_end"]) == ("NAZARA", "results", period_end)
    )
    facts = {
        (f["context"], f["concept"]): (f["value"], f["status"])
        for f in pack.rows["filing_fact"] if f["filing_key"] == filing["filing_key"]
    }
    corrections = {
        c["name"]: c for c in pack.rows["import_correction"] if c["rule"] == periods.RULE
    }
    return filing, facts, corrections


@pytest.mark.parametrize("cls, months", [("half_year", 6), ("full_year", 12)])
def test_a_longer_period_keeps_its_figures_and_the_quarter_says_it_is_not_there(tmp_path, cls, months):
    filing, facts, corrections = release(build(tmp_path, dict(RELEASE, **{"class": cls})))
    assert filing["period_months"] == months
    for name, value in STORED.items():
        assert facts["ytd", name] == (value, "ok")
        assert facts["quarter", name] == (None, "not_in_filing")
        assert (corrections[name]["action"], corrections[name]["as_imported"]) == ("held_back", value)
        assert corrections[name]["corrected"] is None
        assert "made up for this test" in corrections[name]["why"]


def test_a_quarter_with_half_year_dates_stays_a_quarter_and_is_recorded_as_checked(tmp_path):
    filing, facts, corrections = release(build(tmp_path, dict(RELEASE, **{"class": "quarter"})))
    assert filing["period_months"] == 3
    assert facts == {("quarter", name): (value, "ok") for name, value in STORED.items()}
    assert {c["action"] for c in corrections.values()} == {"checked_unchanged"}
    assert corrections["profit"]["as_imported"] == corrections["profit"]["corrected"] == STORED["profit"]


def test_a_filing_nothing_settles_is_held_back_whole(tmp_path):
    filing, facts, corrections = release(build(tmp_path, dict(RELEASE, **{"class": "held_back"})))
    assert filing["period_months"] is None
    assert facts == {("quarter", name): (None, "held_back") for name in STORED}
    assert corrections["profit"]["as_imported"] == STORED["profit"]


def test_a_correction_with_no_answer_to_hang_on_is_a_source_row_with_the_figures(tmp_path):
    """A filing the studies never answered: the harvest's own row, moved to a period of its own."""
    recovered = _with_financials(tmp_path, {"period_end": "30-JUN-2014", "file": "xbrl/NAZARA/OLD.xml"})
    pack = build(
        tmp_path, dict(RELEASE, period_end="2014-06-30", file="xbrl/NAZARA/OLD.xml"),
        recovered=recovered,
    )
    row = next(s for s in pack.rows["source"] if s["locator"].startswith("(period length settled)"))
    assert "NAZARA 2014-06-30 C" in row["locator"]
    assert "made up for this test" in row["detail"] and "profit -339300000.0" in row["detail"]
    assert release(pack)[2] == {}


@pytest.mark.parametrize("change, message", [
    ({"period_end": "2013-06-30"}, "matches 0 filings"),
    ({"symbol": "NOSUCH"}, "matches 0 filings"),
    ({"file": "xbrl/NAZARA/ANOTHER.xml"}, "was not read from"),
    ({"class": "nine_months"}, "unknown class"),
    ({"evidence": " "}, "no evidence"),
])
def test_a_listed_row_that_is_not_exactly_one_filing_stops_the_build(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        build(tmp_path, dict(RELEASE, **change))


def test_a_listed_row_that_matches_two_filings_stops_the_build(tmp_path):
    recovered = _with_financials(tmp_path, {"file": "xbrl/NAZARA/SECOND.xml"})
    with pytest.raises(ValueError, match="matches 2 filings"):
        build(tmp_path, RELEASE, recovered=recovered)


def test_a_filing_listed_twice_stops_the_build(tmp_path):
    with pytest.raises(ValueError, match="listed twice"):
        build(tmp_path, RELEASE, dict(RELEASE, **{"class": "quarter"}))


@pytest.mark.parametrize("value", ["not-quarter", "no", "maybe"])
def test_an_unknown_quarter_context_is_refused_not_read_as_three_months(tmp_path, value):
    recovered = _with_financials(
        tmp_path, {"period_end": "30-JUN-2014", "file": "xbrl/NAZARA/OLD.xml", "quarter_context": value}
    )
    with pytest.raises(ValueError, match="quarter_context"):
        build(tmp_path, recovered=recovered)


def test_the_known_quarter_contexts():
    assert [periods.months_of(v) for v in ("yes", "assumed-OneD", "", None)] == [3, 3, None, None]


def test_the_committed_list_reads_and_every_row_has_its_evidence():
    rows = periods.read_list(periods.LIST)
    assert len(rows) == 78
    assert {row.basis for row in rows} == {"C", "S"}


def _with_financials(tmp_path, changes):
    """The recovered tree with one more financials row: NAZARA's July-September 2025, changed."""
    recovered = tmp_path / "recovered"
    shutil.copytree(RECOVERED, recovered)
    path = next(recovered.rglob("breakout-550/financials.csv"))
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    template = next(r for r in rows if r["file"] == RELEASE["file"])
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(template))
        writer.writeheader()
        writer.writerows([*rows, dict(template, **changes)])
    return recovered
