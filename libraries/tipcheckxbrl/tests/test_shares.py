"""The share count from the shareholding filing, carried across a split."""

from __future__ import annotations

import pytest

from xbrltest import AUBANK, NAZARA
from xbrltest import no_network, xbrl_store  # noqa: F401  (pytest fixtures)
from tipcheckxbrl.shares import NoCount, share_count


def test_the_latest_filing_as_of_the_date_is_used(xbrl_store):
    count = share_count(xbrl_store, NAZARA, "2025-11-11")
    assert count.shares == 370465024.0
    assert count.source.startswith("shareholding filing as of 2025-09-30")
    assert count.filing_id is not None


def test_a_split_after_the_filing_carries_the_count(xbrl_store):
    # As of 27 Sep 2025 the latest filing is June's (92.6M); NAZARA's x4 went ex on 26 Sep.
    count = share_count(xbrl_store, NAZARA, "2025-09-27")
    assert count.shares == 92616256.0 * 4
    assert "x4 split 2025-09-26" in count.source


def test_a_split_before_the_filing_is_already_in_it(xbrl_store):
    assert share_count(xbrl_store, NAZARA, "2025-09-29").shares == 370465024.0


def test_no_filing_by_the_date_is_no_count(xbrl_store):
    assert share_count(xbrl_store, NAZARA, "2025-03-30") == NoCount(
        "no shareholding filing as of 2025-03-30 reports a share count")
    assert isinstance(share_count(xbrl_store, AUBANK, "2025-09-29"), NoCount)


def test_a_close_adjusted_to_a_later_date_gets_the_count_carried_there(xbrl_store):
    # Upstox's close for 23 May 2025, pulled in December, is adjusted for the x4 of 26 Sep 2025.
    count = share_count(xbrl_store, NAZARA, "2025-05-23", carry_to="2026-12-29")
    assert count.shares == 87616256.0 * 4
    assert "the close is adjusted to 2026-12-29" in count.source
    # traded close x the count then == adjusted close x the carried count
    assert 1306.3 * 87616256.0 == pytest.approx((1306.3 / 4) * count.shares)


def test_a_split_the_store_does_not_record_gives_no_count(xbrl_store):
    with xbrl_store:
        xbrl_store.execute("DELETE FROM corporate_action")
    count = share_count(xbrl_store, NAZARA, "2025-05-23", carry_to="2026-12-29")
    assert isinstance(count, NoCount)
    assert "no split or bonus on record" in count.reason
    # an unadjusted close needs no carrying, and so no check
    assert share_count(xbrl_store, NAZARA, "2025-05-23").shares == 87616256.0
