"""Who the company is: renames, re-issued ISINs, and what must never merge."""

from tipcheckseed.identity import CompanyRegister, alias_rows


def test_a_rename_is_one_company_under_two_symbols():
    register = CompanyRegister()
    register.see_isin("PVR", "INE191H01014", "2020-01-02")
    register.see_isin("PVRINOX", "INE191H01014", "2026-10-09")
    companies = register.resolve()
    assert list(companies) == ["PVRINOX"]
    assert register.key_for_symbol("PVR") == "PVRINOX"


def test_a_reissued_isin_is_one_company_with_two_dated_aliases():
    register = CompanyRegister()
    register.see_isin("NAZARA", "INE418L01021", "2022-09-09")
    register.see_isin("NAZARA", "INE418L01021", "2025-08-12")
    register.see_isin("NAZARA", "INE418L01047", "2025-11-12")
    register.see_isin("NAZARA", "INE418L01047", "2026-11-04")
    rows = {row["value"]: row for row in alias_rows(register.resolve()["NAZARA"])}
    assert rows["INE418L01021"]["valid_from"] == "2022-09-09"
    assert rows["INE418L01021"]["valid_to"] == "2025-08-12"
    assert rows["INE418L01047"]["valid_from"] == "2025-11-12"
    assert rows["INE418L01047"]["valid_to"] is None, "the current ISIN keeps an open end"


def test_the_filed_under_symbol_merges_with_the_listed_one():
    register = CompanyRegister()
    register.see_rename("ETERNAL", "ZOMATO", "2025-04-09")
    assert register.key_for_symbol("ZOMATO") == register.key_for_symbol("ETERNAL")


def test_two_companies_that_never_appear_together_stay_apart():
    register = CompanyRegister()
    register.see_isin("NAZARA", "INE418L01047", "2026-01-01")
    register.see_isin("PVRINOX", "INE191H01014", "2026-01-01")
    assert len(register.resolve()) == 2


def test_the_grouping_does_not_depend_on_the_order_the_files_were_read():
    forwards = CompanyRegister()
    forwards.see_isin("PVR", "INE191H01014", "2020-01-02")
    forwards.see_isin("PVRINOX", "INE191H01014", "2026-10-09")
    backwards = CompanyRegister()
    backwards.see_isin("PVRINOX", "INE191H01014", "2026-10-09")
    backwards.see_isin("PVR", "INE191H01014", "2020-01-02")
    assert list(forwards.resolve()) == list(backwards.resolve())


def test_a_symbol_nothing_names_is_not_a_company():
    register = CompanyRegister()
    register.see_symbol("NAZARA", "2026-01-01")
    register.resolve()
    try:
        register.key_for_symbol("SHILPAMED")
    except KeyError:
        return
    raise AssertionError("an unknown symbol must not resolve to a company")
