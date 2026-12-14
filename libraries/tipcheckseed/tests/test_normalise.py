"""Settling the four spellings of a quarter, the three of a time, and the two of a percentage."""

import pytest

from tipcheckseed import normalise as nz


@pytest.mark.parametrize(
    "spelling, expected",
    [("2609", "2026-09-30"), ("1803", "2018-03-31"), ("2412", "2024-12-31"), ("2602", "2026-02-28")],
)
def test_a_quarter_code_becomes_the_period_it_ends(spelling, expected):
    assert nz.quarter_to_period_end(spelling) == expected


def test_a_quarter_code_round_trips(aq="2609"):
    assert nz.period_end_to_quarter(nz.quarter_to_period_end(aq)) == aq


def test_a_quarter_code_that_is_not_one_is_an_error_not_a_guess():
    with pytest.raises(ValueError):
        nz.quarter_to_period_end("Sep-2026")


@pytest.mark.parametrize(
    "spelling", ["30-SEP-2026", "30-Sep-2026", "2026-09-30"]
)
def test_the_three_spellings_of_one_date_agree(spelling):
    assert nz.iso_date(spelling) == "2026-09-30"


@pytest.mark.parametrize(
    "spelling, expected",
    [
        ("2026-10-26 23:46", "2026-10-26T23:46:00+05:30"),
        ("21-OCT-2026 17:03:47", "2026-10-21T17:03:47+05:30"),
        ("15-Oct-2026 19:05:15", "2026-10-15T19:05:15+05:30"),
        ("2026-10-26", "2026-10-26T00:00:00+05:30"),
    ],
)
def test_a_study_time_gets_its_zone_back(spelling, expected):
    assert nz.ist_timestamp(spelling) == expected


def test_a_time_that_already_has_its_zone_is_left_alone():
    assert nz.ist_timestamp("2026-10-26T23:46:00+05:30") == "2026-10-26T23:46:00+05:30"


def test_an_absent_time_stays_absent():
    assert nz.ist_timestamp(None) is None and nz.ist_timestamp("  ") is None


def test_money_is_converted_once_to_rupees():
    assert nz.lakh_to_rupees(3536.0) == 353_600_000.0
    assert nz.crore_to_rupees(2049.0) == 20_490_000_000.0
    assert nz.lakh_to_rupees(None) is None


@pytest.mark.parametrize("given, expected", [(0.3398, 33.98), (33.98, 33.98), (0.8774, 87.74)])
def test_a_share_written_as_a_fraction_becomes_percent(given, expected):
    assert nz.as_percent(given) == pytest.approx(expected)


def test_zero_and_one_percent_are_read_as_they_stand():
    assert nz.as_percent(0.0) == 0.0
    assert nz.as_percent(1.0) == 1.0


@pytest.mark.parametrize("empty", ["", "n/a", "-", None, "None"])
def test_a_missing_number_is_not_there_rather_than_zero(empty):
    assert nz.number(empty) is None


def test_a_number_that_is_zero_is_zero():
    assert nz.number("0") == 0.0


@pytest.mark.parametrize(
    "cons, expected",
    [("Consolidated", "C"), ("Standalone", "S"), ("Non-Consolidated", "S")],
)
def test_the_basis_of_a_filing(cons, expected):
    assert nz.basis_of(cons) == expected


def test_an_unknown_basis_is_an_error():
    with pytest.raises(ValueError):
        nz.basis_of("Combined")


@pytest.mark.parametrize(
    "file_name, family",
    [
        ("xbrl/X/INDAS_1.xml", "indas"),
        ("xbrl/X/INTEGRATED_FILING_INDAS_1.xml", "indas"),
        ("xbrl/X/BANKING_1.xml", "banking"),
        ("xbrl/X/NBFC_INDAS_1.xml", "nbfc"),
        ("xbrl/X/INTEGRATED_FILING_NBFC_INDAS_1.xml", "nbfc"),
        ("xbrl/X/NONINDAS_1.xml", "nonindas"),
        ("xbrl/X/INTEGRATED_FILING_LI_1.xml", "insurer"),
        ("xbrl/X/SOMETHING_ELSE_1.xml", None),
        (None, None),
    ],
)
def test_the_taxonomy_family_is_read_off_the_file_name(file_name, family):
    assert nz.xbrl_format(file_name) == family


def test_a_yearless_date_is_resolved_from_its_own_window():
    assert nz.year_for_daymonth("15 May", "2026-05-04", "2026-11-09") == "2026-05-15"


def test_a_yearless_date_two_years_could_claim_stays_unresolved():
    assert nz.year_for_daymonth("15 May", "2025-01-01", "2026-11-09") is None


def test_a_yearless_date_outside_the_window_stays_unresolved():
    assert nz.year_for_daymonth("15 January", "2026-05-04", "2026-11-09") is None
