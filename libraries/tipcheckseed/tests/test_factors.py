"""The split and bonus factors, and the window a share count is carried across."""

from tipcheckseed.factors import HAND_CODED, ISIN_CHANGES, factor_between, factors_for


def test_the_three_actions_the_study_hand_coded_are_carried_over():
    assert {(a.symbol, a.ex_date, a.factor) for a in HAND_CODED} == {
        ("NAZARA", "2025-09-26", 4.0),
        ("SHILPAMED", "2025-10-03", 2.0),
        ("KOTAKBANK", "2026-01-14", 5.0),
    }


def test_a_company_with_no_action_carries_its_count_unchanged():
    assert factor_between("PVRINOX", "2025-06-30", "2026-11-09") == (1.0, ())
    assert factors_for("PVRINOX") == ()


def test_an_action_inside_the_window_multiplies_the_count():
    factor, applied = factor_between("KOTAKBANK", "2025-12-31", "2026-01-23")
    assert factor == 5.0 and [a.ex_date for a in applied] == ["2026-01-14"]


def test_an_action_already_in_the_filed_count_is_not_applied_twice():
    """NAZARA's 30 September 2025 filing is after its 26 September split, so the split is in it."""
    assert factor_between("NAZARA", "2025-09-30", "2025-11-11") == (1.0, ())


def test_an_action_on_the_as_of_date_itself_is_already_in_the_count():
    assert factor_between("NAZARA", "2025-09-26", "2025-11-11")[0] == 1.0


def test_an_action_on_the_price_date_itself_counts():
    assert factor_between("NAZARA", "2025-06-30", "2025-09-26")[0] == 4.0


def test_the_isin_changes_the_studies_met_are_carried_over():
    assert {symbol for symbol, _, _ in ISIN_CHANGES} == {"KOTAKBANK", "TFCILTD", "NAZARA"}
