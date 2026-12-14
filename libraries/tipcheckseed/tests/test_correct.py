"""`share_count_from_shp/1`: what it corrects, what it leaves alone, and what it says it did."""

import pytest

from tipcheckseed.correct import ShareCounts, correct_eps_implied, hold_back_unpriced


@pytest.fixture
def counts() -> ShareCounts:
    shares = ShareCounts()
    shares.add("NAZARA", "2025-06-30", "2025-07-20 10:00", 92_616_256.0)
    shares.add("NAZARA", "2025-09-30", "2025-10-20 10:00", 370_465_024.0)
    shares.add("KOTAKBANK", "2025-12-31", "2026-01-20 10:00", 1_989_098_595.0)
    shares.add("HONASA", "2024-12-31", "2025-01-20 10:00", 324_824_006.0)
    return shares


def by_name(corrections):
    return {c["name"]: c for c in corrections}


def test_nazara_july_september_2025_is_the_defect_the_rule_exists_for(counts):
    out = correct_eps_implied(
        "NAZARA", "2025-11-11", 79_895_833.33333334,
        {"pe": 28.99545883463081, "pb": 0.6034048120492693, "ev_ebitda": 7.750596336259108,
         "pe_vs_own_median": 0.30621128428176936, "market_value": 20_485_291_666.666668,
         "shares": 79_895_833.33333334},
        counts, "rows4_15.json NAZARA 2509 C",
    )
    assert round(out.values["pe"], 1) == 134.4
    assert round(out.values["pb"], 2) == 2.80
    assert out.values["shares"] == 370_465_024.0
    assert set(out.held_back) == {"ev_ebitda", "pe_vs_own_median"}
    corrections = by_name(out.corrections)
    assert corrections["pe"]["action"] == "corrected"
    assert round(corrections["pe"]["as_imported"], 1) == 29.0
    assert corrections["ev_ebitda"]["action"] == "held_back"
    assert corrections["ev_ebitda"]["corrected"] is None
    assert "370,465,024" in corrections["pe"]["why"]


def test_a_split_between_the_filing_and_the_price_date_is_applied(counts):
    out = correct_eps_implied(
        "KOTAKBANK", "2026-01-23", 9_893_062_360.723879,
        {"pe": 22.38219460560036, "shares": 9_893_062_360.723879}, counts, "ref",
    )
    assert by_name(out.corrections)["shares"]["action"] == "checked_unchanged", (
        "1,989,098,595 x 5 is within 1% of the study's count, so the study's number stands"
    )


def test_within_one_percent_the_studys_own_number_stands(counts):
    out = correct_eps_implied(
        "HONASA", "2025-02-11", 324_986_370.96774197,
        {"pe": 83.5053823670157, "shares": 324_986_370.96774197}, counts, "ref",
    )
    assert out.values["pe"] == 83.5053823670157
    assert out.held_back == ()
    assert by_name(out.corrections)["shares"]["action"] == "checked_unchanged"


def test_the_correction_records_the_filing_and_the_actions_it_used(counts):
    out = correct_eps_implied(
        "NAZARA", "2025-08-11", 76_550_522.64808363,
        {"pe": 87.960611208731, "shares": 76_550_522.64808363}, counts, "ref",
    )
    evidence = by_name(out.corrections)["pe"]["evidence"]
    assert '"as_of":"2025-06-30"' in evidence
    assert '"corporate_actions":[]' in evidence
    assert round(out.values["pe"], 1) == 106.4


def test_no_filing_as_of_the_price_date_holds_the_valuation_back(counts):
    out = correct_eps_implied(
        "NAZARA", "2020-01-01", 1_000.0, {"pe": 10.0, "shares": 1_000.0}, counts, "ref"
    )
    assert "pe" in out.held_back
    assert by_name(out.corrections)["pe"]["action"] == "held_back"


def test_a_valuation_with_no_price_is_held_back_with_its_reason():
    out = hold_back_unpriced(
        {"pe": 28.9955, "pb": 0.6034, "ev_ebitda": None, "market_value": 20_490_000_000.0},
        ("pe", "pb", "ev_ebitda", "market_value"), "events.csv NAZARA 2509 C", "no close on file",
    )
    assert set(out.held_back) == {"pe", "pb", "market_value"}, "a number that is not there is not held back"
    assert all(c["action"] == "held_back" for c in out.corrections)
    assert all(c["why"] == "no close on file" for c in out.corrections)


def test_a_tie_on_the_as_of_date_goes_to_the_later_broadcast_across_months():
    shares = ShareCounts()
    shares.add("X", "2025-01-31", "28-OCT-2025 10:00:00", 100.0)
    shares.add("X", "2025-01-31", "03-NOV-2025 10:00:00", 200.0)
    assert shares.at("X", "2025-12-01").shares == 200.0


def test_an_eps_implied_row_with_no_price_date_is_held_back_with_a_record(counts):
    out = correct_eps_implied(
        "NAZARA", None, 1_000.0, {"pe": 10.0, "shares": 1_000.0}, counts, "ref"
    )
    assert "pe" in out.held_back
    row = by_name(out.corrections)["pe"]
    assert row["action"] == "held_back"
    assert "price date" in row["why"]


class _AnswerRecorder:
    def __init__(self, share_counts):
        self._share_counts = share_counts
        self.answers = []

    def _run_for(self, *key):
        return key

    def _answer(self, run, subject, subject_date, **kwargs):
        self.answers.append(kwargs)


@pytest.mark.parametrize("pdate, words", [
    (None, "no price date"),
    ("2020-01-01", "no shareholding filing as of the price date"),
])
def test_a_held_back_measure_gives_the_reason_it_was_held_back(counts, pdate, words):
    from tipcheckseed.answers import _valuation_from_rows15

    builder = _AnswerRecorder(counts)
    quality = {"pe": 10.0, "shares": 1_000.0, "shares_src": "EPS-implied", "pdate": pdate}
    _valuation_from_rows15(builder, "c1", "s1", "2025-09-30", {"sym": "NAZARA"}, quality, [], "ref")
    (answer,) = builder.answers
    held = {m[0]: m[4] for m in answer["measures_"] if m[3] == "held_back"}
    why = by_name(answer["corrections"])
    assert set(held) == {"pe", "shares"}
    for name, reason in held.items():
        assert words in reason and reason == why[name]["why"]
