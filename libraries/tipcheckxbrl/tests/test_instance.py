"""Reading one instance: which context is the quarter, the year to date and the balance sheet."""

from __future__ import annotations

import pytest

from xbrltest import FIXTURES, NAZARA, locator
from xbrltest import no_network  # noqa: F401  (pytest fixtures)
from tipcheckxbrl.instance import NotAnInstance, read_instance

SEP_2025 = FIXTURES / locator(NAZARA, "INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml")
SEP_2024 = FIXTURES / locator(NAZARA, "INDAS_116761_1315191_15112024045205.xml")
DEC_2024 = FIXTURES / locator(NAZARA, "INDAS_120560_1384089_14022025035830.xml")


def test_a_half_year_filing_gives_the_quarter_the_year_to_date_and_the_balance_sheet():
    inst = read_instance(SEP_2025, "2025-09-30")
    assert inst.quarter_context == "yes"
    assert inst.fy_start == "2025-04-01"
    assert inst.quarter["RevenueFromOperations"] == 5264600000      # Jul-Sep
    assert inst.ytd["RevenueFromOperations"] == 10252300000         # Apr-Sep
    assert inst.ytd["CashFlowsFromUsedInOperatingActivities"] == 383500000
    assert inst.balance["Equity"] == 34720300000
    assert inst.has_balance_sheet
    assert inst.words["DeclarationOfUnmodifiedOpinionOrStatementOnImpactOfAuditQualification"].startswith("Not")


def test_an_older_template_that_dates_its_year_to_date_as_the_quarter_has_no_year_to_date():
    # NSE's pre-2025 template files the "year to date" column (FourD) as Jul-Sep: v4 read that as
    # "cash flow not tagged", and so does this.
    inst = read_instance(SEP_2024, "2024-09-30")
    assert inst.quarter["ProfitLossForPeriod"] == 162400000
    assert inst.ytd == {}
    assert inst.has_balance_sheet


def test_a_third_quarter_filing_carries_no_balance_sheet():
    inst = read_instance(DEC_2024, "2024-12-31")
    assert inst.quarter["ProfitLossForPeriod"] == 136800000
    assert not inst.has_balance_sheet


def test_a_dimensioned_context_never_stands_in_for_the_company():
    inst = read_instance(DEC_2024, "2024-12-31")
    # SegmentRevenue sits on OneD too, but the segment members' own figures are never read.
    assert inst.quarter["RevenueFromOperations"] == 5346900000


def _instance(tmp_path, contexts: str, facts: str):
    path = tmp_path / "f.xml"
    path.write_text(
        '<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"'
        ' xmlns:in="http://example/in">' + contexts + facts + "</xbrli:xbrl>"
    )
    return path


def _context(cid: str, start: str, end: str) -> str:
    return (f'<xbrli:context id="{cid}"><xbrli:entity/><xbrli:period><xbrli:startDate>{start}'
            f'</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate></xbrli:period></xbrli:context>')


def test_a_half_year_oned_is_not_the_quarter(tmp_path):
    path = _instance(tmp_path, _context("OneD", "2026-04-01", "2026-09-30"),
                     '<in:ProfitLossForPeriod contextRef="OneD">5</in:ProfitLossForPeriod>')
    inst = read_instance(path, "2026-09-30")
    assert inst.quarter_context == "not-quarter"
    assert inst.quarter == {}


def test_a_referenced_but_undefined_oned_is_assumed_to_be_the_quarter(tmp_path):
    path = _instance(tmp_path, "", '<in:ProfitLossForPeriod contextRef="OneD">5</in:ProfitLossForPeriod>')
    inst = read_instance(path, "2026-09-30")
    assert inst.quarter_context == "assumed-OneD"
    assert inst.quarter == {"ProfitLossForPeriod": 5.0}


def test_a_file_that_is_not_an_instance_says_so(tmp_path):
    page = tmp_path / "block.xml"
    page.write_text("<html><body>Access Denied</body></html>")
    with pytest.raises(NotAnInstance):
        read_instance(page, "2026-09-30")
    broken = tmp_path / "broken.xml"
    broken.write_text("<xbrl")
    with pytest.raises(NotAnInstance):
        read_instance(broken, "2026-09-30")
