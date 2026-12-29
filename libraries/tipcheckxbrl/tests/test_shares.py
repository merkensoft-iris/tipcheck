"""The share count from the shareholding filing, carried across a split."""

from __future__ import annotations

from xbrltest import AUBANK, NAZARA
from tipcheckxbrl.shares import share_count


def test_the_latest_filing_as_of_the_date_is_used(store):
    count = share_count(store, NAZARA, "2025-11-11")
    assert count.shares == 370465024.0
    assert count.source.startswith("shareholding filing as of 2025-09-30")
    assert count.filing_id is not None


def test_a_split_after_the_filing_carries_the_count(store):
    # As of 27 Sep 2025 the latest filing is June's (92.6M); NAZARA's x4 went ex on 26 Sep.
    count = share_count(store, NAZARA, "2025-09-27")
    assert count.shares == 92616256.0 * 4
    assert "x4 split 2025-09-26" in count.source


def test_a_split_before_the_filing_is_already_in_it(store):
    assert share_count(store, NAZARA, "2025-09-29").shares == 370465024.0


def test_no_filing_by_the_date_is_no_count(store):
    assert share_count(store, NAZARA, "2025-03-30") is None
    assert share_count(store, AUBANK, "2025-09-29") is None
