"""The builder end to end, over the two-company slice of the real study files.

Small enough to run in a second, real enough to catch what matters: the same subject answered by
two files, the correction rule, the formats, and that building twice gives the same bytes.
"""

from __future__ import annotations

import collections

import pytest

from seedtest import NO_PERIODS, RECOVERED, STAGED
from tipcheckseed.build import Builder
from tipcheckseed.inputs import Inputs
from tipcheckstore import connect, pack as packmod, read
from tipcheckstore.loadseed import load_seed


def rows(pack, table):
    return pack.rows.get(table, [])


def test_the_fixture_slice_holds_the_two_companies_and_their_rename(fixture_pack):
    keys = {row["company_key"] for row in rows(fixture_pack, "company")}
    assert keys == {"NAZARA", "PVRINOX"}
    aliases = {(row["company_key"], row["kind"], row["value"]) for row in rows(fixture_pack, "company_alias")}
    assert ("PVRINOX", "nse_symbol", "PVR") in aliases
    assert ("NAZARA", "isin", "INE418L01021") in aliases
    assert ("NAZARA", "isin", "INE418L01047") in aliases


def test_a_release_both_files_answer_is_answered_once(fixture_pack):
    subjects = collections.Counter(
        (row["company_key"], row["check_id"], row["subject"]) for row in rows(fixture_pack, "result")
    )
    assert max(subjects.values()) == 1
    assert fixture_pack.manifest["notes"]["events_rows_shared_with_the_15"] == 16


def test_the_15_companies_rows_win_over_events_csv(fixture_pack):
    """NAZARA's July-September 2025 valuation must be the corrected one, not events.csv's 29.0."""
    by_key = {row["result_key"]: row for row in rows(fixture_pack, "result")}
    key = next(
        k for k, row in by_key.items()
        if row["company_key"] == "NAZARA" and row["check_id"] == "valuation"
        and row["subject"] == "release/2025-09-30/C"
    )
    pe = next(m for m in rows(fixture_pack, "measure") if m["result_key"] == key and m["name"] == "pe")
    assert round(float(pe["value"]), 1) == 134.4
    corrections = {
        c["name"]: c for c in rows(fixture_pack, "import_correction") if c["result_key"] == key
    }
    assert round(corrections["pe"]["as_imported"], 1) == 29.0


def test_the_duplicate_events_copies_are_checked_rather_than_trusted(fixture_pack):
    copies = fixture_pack.manifest["notes"]["events_csv_copies"]
    assert set(copies) == {"events_trailing_stop", "events_v5_weighted", "events_weighted_model"}
    assert all(copy["verdict"] == "duplicate" for copy in copies.values())
    assert all(copy["rows_differing_on_a_shared_column"] == 0 for copy in copies.values())


def test_the_907s_outcome_and_the_scans_numbers_land_on_one_answer(fixture_pack):
    breakouts = [
        row for row in rows(fixture_pack, "result")
        if row["check_id"] == "breakouts" and row["company_key"] == "NAZARA"
    ]
    assert len(breakouts) == 16
    assert sum(1 for row in breakouts if row["code"] == "held") == 6
    assert fixture_pack.manifest["notes"]["long_history_subjects_colliding_with_the_907"] == 0


def test_money_is_in_rupees_and_a_percentage_is_percent(fixture_pack):
    by_key = {row["result_key"]: row for row in rows(fixture_pack, "result")}
    key = next(
        k for k, row in by_key.items()
        if row["company_key"] == "NAZARA" and row["check_id"] == "results_quality"
        and row["subject"] == "release/2026-09-30/C"
    )
    profit = next(m for m in rows(fixture_pack, "measure") if m["result_key"] == key and m["name"] == "profit")
    assert float(profit["value"]) == 353_600_000.0, "pat is in lakh in the study file"
    shareholding = [
        row for row in rows(fixture_pack, "shareholding") if row["promoter_pct"] is not None
    ]
    assert all(0.0 <= float(row["promoter_pct"]) <= 100.0 for row in shareholding)
    assert any(round(float(row["promoter_pct"]), 2) == 33.98 for row in shareholding)


def test_every_measure_written_has_a_definition(fixture_pack):
    defined = {row["name"] for row in rows(fixture_pack, "measure_def")}
    used = {row["name"] for row in rows(fixture_pack, "measure")}
    assert used <= defined


def test_every_answer_belongs_to_a_run_and_a_known_check_version(fixture_pack):
    runs = {row["run_key"]: row for row in rows(fixture_pack, "seed_run")}
    versions = {(row["check_id"], row["version"]) for row in rows(fixture_pack, "check_def")}
    for row in rows(fixture_pack, "result"):
        run = runs[row["run_key"]]
        assert run["company_key"] == row["company_key"] and run["check_id"] == row["check_id"]
        assert (run["check_id"], run["version"]) in versions
        assert run["origin"] == "study_import"


def test_a_hand_coded_action_for_a_company_the_data_does_not_hold_is_skipped(fixture_pack):
    companies = {row["company_key"] for row in rows(fixture_pack, "company")}
    assert "SHILPAMED" not in companies and "KOTAKBANK" not in companies
    skipped = fixture_pack.manifest["notes"]["corporate_actions_skipped_no_company"]
    assert any("SHILPAMED" in line for line in skipped)
    assert {row["company_key"] for row in rows(fixture_pack, "corporate_action")} <= companies


def test_the_manifest_says_what_the_pack_was_built_from(fixture_pack):
    names = {entry["name"]: entry for entry in fixture_pack.manifest["inputs"]}
    assert len(names) == 15, "the 14 study inputs and the committed list of settled periods"
    assert all(entry.get("sha256") for entry in names.values())
    assert names["rows4_15"]["study_id"] == "results-reaction-18-v4-forward"
    assert fixture_pack.manifest["generator_sha256"]


def test_building_twice_gives_byte_identical_sums(tmp_path):
    first = packmod.write_pack(Builder(Inputs(STAGED, RECOVERED), period_lengths=NO_PERIODS).run(), tmp_path / "a")
    second = packmod.write_pack(Builder(Inputs(STAGED, RECOVERED), period_lengths=NO_PERIODS).run(), tmp_path / "b")
    assert (first / "SHA256SUMS").read_text() == (second / "SHA256SUMS").read_text()


def test_an_input_that_is_not_there_names_every_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError) as caught:
        Builder(Inputs(tmp_path / "nowhere", tmp_path / "also-nowhere")).run()
    assert "rows4_15" in str(caught.value) and "events" in str(caught.value)


def test_the_pack_loads_and_the_cards_read_back(tmp_path, fixture_pack):
    out = packmod.write_pack(fixture_pack, tmp_path / "seed")
    conn = connect(tmp_path / "t.sqlite")
    outcome = load_seed(conn, out)
    assert outcome.companies == 2
    cid = read.find_company(conn, "NAZARA")[0]["company_id"]
    assert read.card_price_reaction(conn, cid)["tally"].counts == {
        "followed": 1, "ignored": 5, "opposed": 2
    }
    card = read.card_shareholding(conn, cid)
    assert round(card["pledged_pct_of_promoter"], 1) == 87.7
    assert load_seed(conn, out).added == 0


def _build_with_extra_financials_row(tmp_path, *, extra_first):
    """The fixture tree with a PVRINOX file the 15's own rows do not carry, listed for two periods."""
    import shutil

    staged, recovered = tmp_path / "staged", tmp_path / "recovered"
    shutil.copytree(STAGED, staged)
    shutil.copytree(RECOVERED, recovered)
    path = next(recovered.rglob("breakout-550/financials.csv"))
    header, *body = path.read_text().splitlines()
    template = next(r for r in body if r.startswith("PVRINOX,"))
    fields = template.split(",")
    columns = header.split(",")
    fields[columns.index("file")] = "xbrl/PVRINOX/TWO_PERIODS.xml"
    fields[columns.index("period_end")] = "30-JUN-2013"
    earlier = ",".join(fields)
    fields[columns.index("period_end")] = "30-JUN-2014"
    later = ",".join(fields)
    body = ([earlier, later] if extra_first else [later, earlier]) + body
    path.write_text("\n".join([header, *body]) + "\n")
    builder = Builder(Inputs(staged, recovered), period_lengths=NO_PERIODS)
    builder.run()
    return builder._notes["results_filings_held_back"]


@pytest.mark.parametrize("extra_first", [False, True])
def test_a_file_listed_for_two_periods_loads_against_the_later_whatever_the_row_order(
    tmp_path, extra_first
):
    held = _build_with_extra_financials_row(tmp_path, extra_first=extra_first)
    ours = [h for h in held if h["file"] == "xbrl/PVRINOX/TWO_PERIODS.xml"]
    assert [(h["period_end"], h["loaded_against"]) for h in ours] == [("2013-06-30", "2014-06-30")]
