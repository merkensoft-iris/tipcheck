"""The acceptance check against events.csv, on NAZARA's July-September 2025 row."""

from __future__ import annotations

import csv

from xbrltest import NAZARA, NOW, Closes, Direction
from xbrltest import data_dir, no_network, xbrl_store  # noqa: F401  (pytest fixtures)
from tipcheckxbrl import compare as comparing
from tipcheckxbrl.run import recompute_company

# NAZARA 2509 C as events.csv has it (the step-5 columns only)
ROW = {
    "sym": "NAZARA", "quarter": "2509", "basis": "C",
    "margin_pp": "3.4703", "oi_share_pct": "606.9462", "exc_share_pct": "-2695.8444", "tax_pp": "-20.1588",
    "core_yoy_pct": "-234.3348", "fc_yoy_pct": "286.8571", "debt_6m_pct": "-39.9377",
    "signs_list": "margin up; exceptional loss",
    "de": "0.0244", "de_ch": "0.0015", "goodwill_pct": "15.0491", "ocf_pat_pct": "220.2757",
    "fcf_positive": "0", "rec_gap_pp": "",
    "pe": "28.9955", "pb": "0.6034", "ev_ebitda": "7.7506", "pe_vs_own": "0.3062",
}


def test_compare_counts_agreement_and_lists_each_difference(xbrl_store, data_dir, tmp_path):
    recompute_company(xbrl_store, NAZARA, data_dir, now=lambda: NOW,
                      step1=Direction({"2025-09-30": "down"}),
                      prices=Closes({"2025-11-12": ("2025-11-11", 256.4), "2025-08-12": ("2025-08-11", 1401.5)}))
    events = tmp_path / "events.csv"
    with open(events, "w", newline="") as f:
        writer = csv.DictWriter(f, list(ROW))
        writer.writeheader()
        writer.writerow(ROW)
    result = comparing.compare(xbrl_store, events)
    agree = {name for (_, name), c in result.counts.items() if c["agree"]}
    assert {"margin_change", "other_income_share", "tax_change", "core_profit_yoy", "finance_cost_yoy",
            "borrowings_6m", "signs_list", "goodwill_share", "ocf_vs_pat", "fcf_positive"} <= agree
    assert result.counts[("balance_sheet", "receivables_gap")]["neither"] == 1
    # v4 priced this release on its EPS-implied count; the recompute on the filed one
    assert result.counts[("valuation", "pe")]["differ"] == 1
    differences = {(r["measure"], r["kind"]) for r in result.rows}
    assert ("pe", "differ") in differences and ("pb", "differ") in differences
    comparing.write_differences(result, tmp_path / "differences.csv")
    assert (tmp_path / "differences.csv").read_text().startswith("sym,quarter,basis,check,measure")
