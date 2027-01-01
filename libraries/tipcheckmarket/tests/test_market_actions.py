"""What NSE's own words say about a split or a bonus, and what they do not."""

from __future__ import annotations

import pytest

from tipcheckmarket.actions import BadList, Ratio, names_an_action, ratio, read_actions


@pytest.mark.parametrize(
    "purpose, kind, factor",
    [
        ("BONUS 1:1", "bonus", 2),
        ("BONUS- 1:2", "bonus", 1.5),
        ("BONUS 2:1/DIV-RS 3", "bonus", 3),
        ("FV SPLT FRM RS 10 TO RE 1", "split", 10),
        ("FVSPLT FRM RS 10 TO Re 1", "split", 10),
        ("FV SPLT FRM RS10 TO RS2", "split", 5),
        ("FV SPLT FRM RS 5 TO RS 2", "split", 2.5),
        ("FVSPLT RS10 TO RS5PERSH", "split", 2),
        ("FVSPLTFRM10TO1", "split", 10),
        ("FVSPLTFRM RS10 TO RE0.10", "split", 100),
        ("FV SPLT FRM RS 10/- TO RS 5", "split", 2),
        ("BON 1:2/SPLIT RS2 TO RE1", "bonus+split", 3),
        ("BON1:1/FVSPLTFRMRS5TORS2", "bonus+split", 5),
        ("CNSLDATN RE 1 TO RS 10", "consolidation", 0.1),
        ("CONSOLIDATION-RE1 TO RS10", "consolidation", 0.1),
    ],
)
def test_a_ratio_is_read_from_nses_words(purpose, kind, factor):
    assert names_an_action(purpose)
    found = ratio(purpose)
    assert found.kind == kind and found.factor == pytest.approx(factor)


@pytest.mark.parametrize(
    "purpose",
    [
        "FV SPLT FRM RS 10/- TO RS",  # cut off by NSE
        "FV SPLT FRM RS 126.18 TO",
        "BON 1:1/FVSPLT FRM RS 10",  # the bonus alone would be half the story
        "CAP REDN/CONSOLIDATION",
        "BONUS NCRPS1:116",  # preference shares
        "SCH AGMT-BONUS DEBT1:1",  # debentures
        "BONUS 1:0",
    ],
)
def test_a_text_with_no_ratio_of_shares_gives_none(purpose):
    assert names_an_action(purpose) and ratio(purpose) is None


@pytest.mark.parametrize("purpose", ["DIVIDEND - RS 2 PER SHARE", "RIGHTS 1:5 @ PRM RS 90", "AGM", "DEMERGER"])
def test_other_actions_are_not_taken_for_one(purpose):
    assert not names_an_action(purpose) and ratio(purpose) is None


def listing(tmp_path, *rows, header="symbol,series,ex_date,purpose,last_listed,listed_at_ex"):
    path = tmp_path / "corporate-actions.csv"
    path.write_text("\n".join((header, *rows)) + "\n")
    return path


def test_only_shares_still_listed_at_the_ex_date_are_taken(tmp_path):
    actions, through = read_actions(listing(
        tmp_path,
        "ALPHA,BE EQ,2024-07-03,BONUS 1:1,2024-07-02,yes",
        "MOVED,EQ,2024-07-03,BONUS 1:1,2024-06-28,no",
        "LATER,EQ,2024-09-03,BONUS 1:1,2024-07-09,pending",
        "SMALL,SM,2024-07-03,BONUS 1:1,2024-07-02,yes",
        "PAYER,EQ,2024-07-03,DIV-RS 2,2024-07-02,yes",
        "BOND,GS,,INTEREST PAYMENT,2024-07-01,",
    ))  # fmt: skip
    assert [a.symbol for a in actions] == ["ALPHA"] and through == "2024-07-09"


def test_a_list_that_is_not_one_is_refused(tmp_path):
    with pytest.raises(BadList, match="no column purpose"):
        read_actions(listing(tmp_path, header="symbol,series,ex_date,last_listed,listed_at_ex"))
    with pytest.raises(BadList, match="'03/07/2024' is not a date"):
        read_actions(listing(tmp_path, "ALPHA,EQ,03/07/2024,BONUS 1:1,2024-07-02,yes"))


def test_ratio_is_a_plain_value():
    assert ratio("bonus 1:1") == Ratio("bonus", 2.0)
