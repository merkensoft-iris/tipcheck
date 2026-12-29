"""Turning one release's `QuarterResult` into an answer `tipcheckstore.save_run` can take.

`results_quality` already exists in `check_def` (the seed's `study_import` version); this module
adds the recompute's own version beside it, per the design's rule: one `check_run` per check,
`origin = recomputed`, `study_id = recompute:v3v4`, version `recompute-v3v4/3`. The version rises when
answers change, so that the old ones are replaced, not kept as current: version 1 read half-year
figures as a quarter's, and in version 2 step 5, whose signs share this answer and its version, went
by the file's dates alone for the period a filing covers.
"""

from __future__ import annotations

import json

from tipcheckstore import Answer, Measure

from .direction import QuarterResult

CHECK_ID = "results_quality"
VERSION = "recompute-v3v4/3"
ORIGIN = "recomputed"
STUDY_ID = "recompute:v3v4"
PARAMS = json.dumps(
    {
        "basis": "year on year where the same quarter exists, else the previous quarter",
        "flat_band_pct": 5.0,
    }
)
TITLE = "How good the latest quarter really is"
CARD_ORDER = 1

# name, label, unit, description - the measures this step writes, matching measure_def.csv's own
# existing results_quality rows (the study_import seed already carries these labels).
MEASURE_DEFS = (
    ("direction", "Direction", "text", "up, down or about the same, inside the 5% band"),
    ("size", "Size of the change", "text", ""),
    ("base_used", "Base used", "text", "Year on year where the same quarter exists, else the previous quarter"),
    ("profit", "Profit for the quarter", "INR", "Profit after tax as the filing reports it, in rupees"),
    ("profit_base", "Profit it is measured against", "INR", "The same quarter a year earlier, else the previous quarter"),
    ("profit_change", "Profit change", "pct", "Against the base the study used"),
    ("profit_yoy", "Profit change year on year", "pct", ""),
    ("profit_qoq", "Profit change on the previous quarter", "pct", ""),
    ("loss_flag", "Loss in the quarter or its base", "text", ""),
    ("revenue_agrees", "Revenue agrees with profit", "text", ""),
    ("revenue_yoy", "Revenue change year on year", "pct", ""),
    ("revenue_qoq", "Revenue change on the previous quarter", "pct", ""),
    ("acceleration", "Against the prior quarter's growth", "text", ""),
    ("quarter_context", "Quarter figures or year to date", "text", "The harvest's own reading of what the filing reports"),
)


def subject_for(result: QuarterResult) -> str:
    return f"release/{result.row.period_end.isoformat()}/{result.row.basis}"


def _previous_quarter_measure(name: str, pct: float | None, result: QuarterResult) -> Measure:
    if result.previous_not_a_quarter:
        return Measure(name, status="unavailable", reason="the filing before this one does not give its quarter alone")
    if result.previous_row is None:
        return Measure(name, status="unavailable", reason="no release for the quarter immediately before this one")
    if pct is None:
        return Measure(name, status="not_computed", reason="the previous quarter's figure is exactly zero")
    return Measure(name, value=pct)


def build_answer(company_id: int, filing_id: int, base_filing_id: int | None, result: QuarterResult) -> Answer:
    """One subject's answer - `result.status` must be "ok"."""
    if not result.ok:
        raise ValueError(f"{result.row.symbol} {result.row.period_end} is not answerable ({result.status})")

    measures = [
        Measure("direction", text=result.direction),
        Measure("size", text=result.size),
        Measure("base_used", text=result.base_used),
        Measure("profit", value=result.row.profit),
        Measure("profit_base", value=result.base_row.profit),
        Measure("profit_change", value=result.profit_change_pct),
        Measure("loss_flag", text=result.loss_flag),
        Measure("revenue_agrees", text=result.revenue_agrees),
    ]
    if result.acceleration is not None:
        measures.append(Measure("acceleration", text=result.acceleration))
    if result.profit_yoy_pct is not None:
        measures.append(Measure("profit_yoy", value=result.profit_yoy_pct))
    measures.append(_previous_quarter_measure("profit_qoq", result.profit_qoq_pct, result))
    if result.revenue_yoy_pct is not None:
        measures.append(Measure("revenue_yoy", value=result.revenue_yoy_pct))
    measures.append(_previous_quarter_measure("revenue_qoq", result.revenue_qoq_pct, result))
    if result.row.quarter_context:
        measures.append(Measure("quarter_context", text=result.row.quarter_context))

    inputs = [("filing", filing_id)]
    if base_filing_id is not None and base_filing_id != filing_id:
        inputs.append(("filing", base_filing_id))

    return Answer(
        company_id=company_id,
        check_id=CHECK_ID,
        subject=subject_for(result),
        subject_date=result.row.period_end.isoformat(),
        code=result.direction,
        status="ok",
        measures=measures,
        inputs=inputs,
    )


UNANSWERED_STATUS = {
    "no_file": "not_in_filing",
    "no_data": "not_in_filing",
    "not_a_quarter": "not_in_filing",
    "held_back": "held_back",
    "period_not_settled": "held_back",
    "no_base": "unavailable",
    "no_previous_quarter": "unavailable",
    "undefined_base": "not_computed",
}
"""Why the method did not answer a release, in the store's own status vocabulary."""


def build_unanswered(company_id: int, filing_id: int, result: QuarterResult) -> Answer:
    """What replaces an earlier recompute's answer for a release this version cannot answer: the
    status and the reason, no direction and no figure."""
    return Answer(
        company_id=company_id,
        check_id=CHECK_ID,
        subject=subject_for(result),
        subject_date=result.row.period_end.isoformat(),
        status=UNANSWERED_STATUS[result.status],
        reason=result.reason,
        inputs=[("filing", filing_id)],
    )
