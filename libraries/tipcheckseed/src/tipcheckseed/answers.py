"""Turning each study file's rows into answers the save routine can take.

One function per study file. Each decides the subject, the code, the status and the measures, and
lists what the answer read — so "where every number comes from" works from the seed onward, not
only once checks run.

Two rules run through all of them. A number that is not there says *which* kind of not-there it
is and never reads as 0. And where two files answer the same subject, one is current: the 15
companies' own rows stand over `events.csv`, and the 907 scan's outcome carries `breakouts.csv`'s
numbers on the one answer rather than a second.
"""

from __future__ import annotations

import json
from typing import Any

from . import normalise as nz
from .correct import correct_eps_implied, hold_back_unpriced

V4F = "results-reaction-18-v4-forward"
EVENTS_STUDY = "weighted-selection-breakout"
SCAN_STUDY = "breakout-scan"
LONG_STUDY = "breakout-long-history"
GATES_STUDY = "breakout-investigation-62"

UNPRICED_VALUATION = ("pe", "pb", "ev_ebitda", "market_value")
UNPRICED_WHY = (
    "events.csv carries this valuation but not the close it was struck on, so the share count "
    "behind it cannot be checked against the shareholding filing at import. The recompute prices "
    "these releases again under the same rule."
)


def _m(name, value=None, text=None, status="ok", reason=None):
    return (name, value, text, status, reason)


def _nums(row: dict[str, Any], pairs: dict[str, str]) -> list[tuple]:
    """Measures for the numbers that are there. A blank cell is left out, not stored as 0."""
    out = []
    for name, column in pairs.items():
        value = nz.number(row.get(column))
        if value is not None:
            out.append(_m(name, value=value))
    return out


def _words(row: dict[str, Any], pairs: dict[str, str]) -> list[tuple]:
    out = []
    for name, column in pairs.items():
        value = nz.word(row.get(column))
        if value is not None:
            out.append(_m(name, text=value))
    return out


def _subject(period_end: str, basis: str) -> str:
    return f"release/{period_end}/{basis}"


# --- the 15 companies' own rows ------------------------------------------


def rows15_answers(builder) -> None:
    """`rows4_15.json`: 387 releases of 15 companies, and `cases.json`'s forward windows."""
    rows = builder.inputs.json("rows4_15")
    source = builder._file_sources["rows4_15"]
    cases_source = builder._file_sources["cases"]
    basis_of: dict[tuple[str, str], str] = {}
    subjects: set[tuple[str, str, str]] = set()

    for row in rows:
        symbol = row["sym"]
        period_end = nz.quarter_to_period_end(row["q"])
        basis = row["basis"]
        basis_of[(symbol, row["q"])] = basis
        subjects.add((symbol, period_end, basis))
        company = builder.company_of(symbol)
        subject = _subject(period_end, basis)
        filing_key = builder._filing_keys.get(
            builder.locator_for(row["file"] or None, symbol, period_end, basis)
        )
        reads = [("source", source)] + ([("filing", filing_key)] if filing_key else [])
        ref = f"rows4_15.json {symbol} {row['q']} {basis}"

        _price_reaction_from_rows15(builder, company, subject, period_end, row, reads)
        if row.get("status") != "ok":
            continue
        quality = row.get("q4") or {}
        _results_quality_from_rows15(builder, company, subject, period_end, row, quality, reads)
        _valuation_from_rows15(builder, company, subject, period_end, row, quality, reads, ref)
        _balance_sheet_from_rows15(builder, company, subject, period_end, quality, reads)
        if row.get("news"):
            _risks_news_from_rows15(builder, company, subject, period_end, row, reads, source)

    _vs_market_from_cases(builder, basis_of, cases_source)
    builder._notes["rows4_15_subjects"] = len(subjects)
    builder._rows15_subjects = subjects


def _price_reaction_from_rows15(builder, company, subject, period_end, row, reads) -> None:
    run = builder._run_for(company, "price_reaction", V4F)
    status, reason = _reaction_status(row)
    settled = builder.period_length_of(company, subject)
    if settled is not None and status == "ok" and nz.word(row.get("v1")) == "n/a":
        reason = settled.not_judged_because
        reads = [*reads, ("source", builder._period_source)]
    measures = []
    if status == "ok":
        measures += _nums(row, {
            "reaction_return": "r1", "reaction_2session": "r2", "reaction_5session": "r5",
            "gap": "gap", "market_move": "mkt1", "excess_vs_market": "x1",
            "sector_move": "sec_rx", "excess_vs_sector": "x_sec", "sector_pre5": "sec_pre5",
            "runup20": "ru20", "runup60": "ru60", "dist_250d_high": "dist_high",
            "market_breadth": "breadth", "market_ch20": "nb_ch20",
            "days_to_reaction": "days_to_rx", "india_vix": "vix",
        })
        measures += _words(row, {
            "reaction_session": "session", "first_session": "first", "timing": "timing",
            "market_gate": "gate", "market_vs_results": "mkt_vs",
            "sector_vs_results": "sec_vs", "series": "series",
        })
    measures.append(_m("released_at", text=nz.ist_timestamp(row.get("released"))))
    code = nz.word(row.get("v1"))
    builder._answer(
        run, subject, period_end,
        code=None if code == "n/a" else code,
        status=status, reason=reason,
        text=None if status == "ok" else reason,
        measures_=measures, inputs_=reads,
    )


def _reaction_status(row) -> tuple[str, str | None]:
    status = row.get("status") or ""
    if status == "ok":
        if nz.word(row.get("v1")) == "n/a":
            return "ok", "the result that set off a breakout is not judged by its own reaction"
        return "ok", None
    if status.startswith("before price history"):
        return "before_price_history", "the price history the study used starts 1 February 2025"
    if status.startswith("sealed"):
        return "too_recent", status
    return "not_measured", status or None


def _results_quality_from_rows15(builder, company, subject, period_end, row, quality, reads) -> None:
    run = builder._run_for(company, "results_quality", V4F)
    measures = _nums(row, {
        "profit_change": "chg", "profit_yoy": "pat_yoy", "profit_qoq": "pat_qoq",
        "revenue_yoy": "rev_yoy", "revenue_qoq": "rev_qoq", "eps_yoy": "eps_yoy",
        "eps_qoq": "eps_qoq",
    })
    for name, value in (
        ("profit", nz.lakh_to_rupees(nz.number(row.get("pat")))),
        ("profit_base", nz.lakh_to_rupees(nz.number(row.get("base")))),
    ):
        if value is not None:
            measures.append(_m(name, value=value))
    measures += _nums(quality, {
        "margin": "margin", "margin_change": "margin_pp", "tax_change": "tax_pp",
        "other_income_share": "oi_share", "exceptional_share": "exc_share",
        "core_profit_yoy": "core_yoy", "finance_cost_yoy": "fc_yoy", "borrowings_6m": "debt_6m",
    })
    measures += _words(row, {
        "direction": "dir", "size": "size", "base_used": "how", "acceleration": "accel",
        "revenue_agrees": "rev_agree", "loss_flag": "loss_flag", "quarter_context": "qc",
    })
    measures += _words(quality, {"audit": "audit"})
    against = quality.get("against") or []
    measures.append(_m("signs_against", value=float(len(against))))
    if against:
        measures.append(_m("signs_list", text="; ".join(against)))
    builder._answer(
        run, subject, period_end, code=nz.word(row.get("dir")), measures_=measures, inputs_=reads
    )


def _valuation_from_rows15(builder, company, subject, period_end, row, quality, reads, ref) -> None:
    run = builder._run_for(company, "valuation", V4F)
    values: dict[str, float | None] = {
        "pe": nz.number(quality.get("pe")),
        "pb": nz.number(quality.get("pb")),
        "ev_ebitda": nz.number(quality.get("ev_ebitda")),
        "pe_vs_own_median": nz.number(quality.get("pe_own")),
        "market_value": nz.number(quality.get("mcap")),
        "shares": nz.number(quality.get("shares")),
    }
    corrections: list[dict[str, Any]] = []
    held: tuple[str, ...] = ()
    if (quality.get("shares_src") or "").startswith("EPS-implied"):
        outcome = correct_eps_implied(
            row["sym"], nz.word(quality.get("pdate")), values.get("shares"), values,
            builder._share_counts, ref,
        )
        values, held, corrections = outcome.values, outcome.held_back, outcome.corrections
    why_held = {c["name"]: c["why"] for c in corrections if c["action"] == "held_back"}
    measures = []
    for name in ("pe", "pb", "ev_ebitda", "pe_vs_own_median", "market_value", "shares"):
        value = values.get(name)
        if name in held:
            measures.append(_m(name, value=None, status="held_back", reason=why_held[name]))
        elif value is not None:
            measures.append(_m(name, value=value))
    measures += _nums(quality, {"price": "px", "ttm_profit": "ttm", "pe_vs_sector": "pe_sector"})
    measures += _words(quality, {"price_date": "pdate", "shares_source": "shares_src"})
    builder._answer(
        run, subject, period_end, measures_=measures, inputs_=reads, corrections=corrections
    )


def _balance_sheet_from_rows15(builder, company, subject, period_end, quality, reads) -> None:
    run = builder._run_for(company, "balance_sheet", V4F)
    measures = _nums(quality, {
        "de": "de", "de_change": "de_ch", "fcf": "fcf", "ocf_vs_pat": "ocf_pat",
        "receivables_gap": "rec_gap", "goodwill_share": "gw",
    })
    measures += _words(quality, {"balance_sheet_quarter": "bs_q"})
    builder._answer(run, subject, period_end, measures_=measures, inputs_=reads)


def _risks_news_from_rows15(builder, company, subject, period_end, row, reads, source) -> None:
    run = builder._run_for(company, "risks_news", V4F)
    news = row["news"]
    items = news.get("items") or []
    for item in items:
        builder.pack.add("news_item", {
            "news_key": builder._key("news"), "company_key": company,
            "published_at": nz.ist_timestamp(item.get("d")), "subject": nz.word(item.get("sub")),
            "title": nz.word(item.get("title")), "url": nz.word(item.get("url")),
            "categories": json.dumps(item.get("cats") or [], separators=(",", ":")),
            "source_key": source,
        })
    measures = [
        _m("news_items", value=float(len(items))),
        _m("window_from", text=nz.word(news.get("lo"))),
        _m("window_to", text=nz.word(news.get("hi"))),
        _m("coverage", text=nz.word(news.get("cov"))),
        _m("deal_coverage", text=nz.word(news.get("cov_deals"))),
    ]
    categories = news.get("cats") or []
    if categories:
        measures.append(_m("categories", text="; ".join(categories)))
    builder._answer(
        run, subject, period_end,
        code="flagged" if items else "nothing flagged",
        measures_=[m for m in measures if m[1] is not None or m[2] is not None],
        inputs_=reads,
    )


def _vs_market_from_cases(builder, basis_of, cases_source) -> None:
    """`cases.json` `rel15`: the forward windows for 75 of the 15 companies' releases."""
    cases = builder.inputs.json("cases")
    for case in cases.get("rel15", []):
        symbol, quarter = case["sym"], case["q"]
        basis = basis_of.get((symbol, quarter))
        if basis is None:
            continue
        period_end = nz.quarter_to_period_end(quarter)
        company = builder.company_of(symbol)
        run = builder._run_for(company, "vs_market", V4F)
        measures: list[tuple] = []
        complete = 0
        for window in (5, 10, 21, 42, 63):
            block = (case.get("f") or {}).get(str(window))
            if block is None:
                for key in ("ret", "x_nb", "x_sec"):
                    measures.append(_m(
                        f"fwd{window}_{key}", status="too_recent",
                        reason=f"the {window}-session window is cut by the study's 9 November 2026 seal",
                    ))
                continue
            complete += 1
            for key in ("ret", "x_nb", "x_sec"):
                value = nz.number(block.get(key))
                measures.append(
                    _m(f"fwd{window}_{key}", value=value) if value is not None
                    else _m(f"fwd{window}_{key}", status="not_measured")
                )
            if nz.word(block.get("end")):
                measures.append(_m(f"fwd{window}_end", text=block["end"]))
            if window in (21, 63) and block.get("back") is not None:
                measures.append(_m(f"fwd{window}_back", text="yes" if block["back"] else "no"))
        pre = case.get("pre10") or {}
        for key in ("ret", "x_nb", "x_sec"):
            value = nz.number(pre.get(key))
            if value is not None:
                measures.append(_m(f"pre10_{key}", value=value))
        builder._answer(
            run, _subject(period_end, basis), period_end,
            status="ok" if complete else "too_recent",
            reason=None if complete else "every forward window is cut by the study's seal",
            measures_=measures, inputs_=[("source", cases_source)],
        )


# --- the 550's releases ---------------------------------------------------


def events_answers(builder) -> None:
    """`events.csv`: every priced release of the 550, under five checks."""
    source = builder._file_sources["events"]
    covered = getattr(builder, "_rows15_subjects", set())
    shared = 0
    for row in builder.inputs.rows("events"):
        symbol = row["sym"]
        period_end = nz.quarter_to_period_end(row["quarter"])
        basis = row["basis"]
        if (symbol, period_end, basis) in covered:
            shared += 1
            continue
        company = builder.company_of(symbol)
        subject = _subject(period_end, basis)
        filing_key = _filing_for_events(builder, company, period_end, basis)
        reads = [("source", source)] + ([("filing", filing_key)] if filing_key else [])
        ref = f"events.csv {symbol} {row['quarter']} {basis}"

        verdict = nz.word(row.get("verdict"))
        measures = _nums(row, {
            "reaction_return": "reaction_ret_pct", "market_move": "mkt_reaction_pct",
            "sector_move": "sec_reaction_pct", "runup10": "runup10_pct", "runup20": "runup20_pct",
            "runup60": "runup60_pct", "dist_250d_high": "dist_250d_high_pct",
            "sector_pre5": "sec_pre5_pct", "market_breadth": "breadth_pct",
            "market_ch20": "nb_ch20_pct", "days_to_reaction": "days_to_reaction",
            "india_vix": "vix",
        })
        measures += _words(row, {
            "reaction_session": "reaction_session", "first_session": "first_session",
            "timing": "timing", "market_gate": "gate", "market_vs_results": "mkt_vs",
            "sector_vs_results": "sec_vs",
        })
        measures.append(_m("released_at", text=nz.ist_timestamp(row.get("released"))))
        builder._answer(
            builder._run_for(company, "price_reaction", EVENTS_STUDY), subject, period_end,
            code=None if verdict == "n/a" else verdict,
            reason=("this release is not judged by its own reaction" if verdict == "n/a" else None),
            measures_=measures, inputs_=reads,
        )

        quality = _nums(row, {
            "profit_change": "profit_chg_pct", "profit_base": "profit_base",
            "revenue_yoy": "rev_yoy_pct", "margin_change": "margin_pp", "tax_change": "tax_pp",
            "other_income_share": "oi_share_pct", "exceptional_share": "exc_share_pct",
            "core_profit_yoy": "core_yoy_pct", "finance_cost_yoy": "fc_yoy_pct",
            "borrowings_6m": "debt_6m_pct", "signs_against": "signs_against_n",
        })
        quality += _words(row, {
            "direction": "profit_dir", "size": "size", "acceleration": "accel",
            "revenue_agrees": "rev_agree", "loss_flag": "loss_flag", "audit": "audit",
            "signs_list": "signs_list",
        })
        builder._answer(
            builder._run_for(company, "results_quality", EVENTS_STUDY), subject, period_end,
            code=nz.word(row.get("profit_dir")), measures_=quality, inputs_=reads,
        )

        values = {
            "pe": nz.number(row.get("pe")), "pb": nz.number(row.get("pb")),
            "ev_ebitda": nz.number(row.get("ev_ebitda")),
            "market_value": nz.crore_to_rupees(nz.number(row.get("mcap_cr"))),
        }
        outcome = hold_back_unpriced(values, UNPRICED_VALUATION, ref, UNPRICED_WHY)
        valuation = [
            _m(name, status="held_back", reason=UNPRICED_WHY)
            for name in UNPRICED_VALUATION
            if values.get(name) is not None
        ]
        own = nz.number(row.get("pe_vs_own"))
        if own is not None:
            valuation.append(_m("pe_vs_own_median", value=own))
        sector = nz.number(row.get("pe_vs_sector"))
        if sector is not None:
            valuation.append(_m("pe_vs_sector", value=sector))
        builder._answer(
            builder._run_for(company, "valuation", EVENTS_STUDY), subject, period_end,
            status="held_back" if outcome.corrections else "ok",
            reason=UNPRICED_WHY if outcome.corrections else None,
            measures_=valuation, inputs_=reads, corrections=outcome.corrections,
        )

        balance = _nums(row, {
            "ocf_vs_pat": "ocf_pat_pct", "de": "de", "de_change": "de_ch",
            "receivables_gap": "rec_gap_pp", "goodwill_share": "goodwill_pct",
        })
        balance += _words(row, {"fcf_positive": "fcf_positive"})
        builder._answer(
            builder._run_for(company, "balance_sheet", EVENTS_STUDY), subject, period_end,
            measures_=balance, inputs_=reads,
        )

        windows: list[tuple] = []
        complete = 0
        for window in (21, 63):
            status = nz.word(row.get(f"status_{window}")) or "not_measured"
            if status == "ok":
                complete += 1
                for key, column in (
                    ("ret", f"fwd{window}_ret"), ("nb", f"fwd{window}_nb"),
                    ("x_nb", f"fwd{window}_x_nb"), ("sec", f"fwd{window}_sec"),
                    ("x_sec", f"fwd{window}_x_sec"),
                ):
                    value = nz.number(row.get(column))
                    if value is not None:
                        windows.append(_m(f"fwd{window}_{key}", value=value))
                end = nz.word(row.get(f"fwd{window}_end"))
                if end:
                    windows.append(_m(f"fwd{window}_end", text=end))
                back = nz.word(row.get(f"fwd{window}_back_to_pre_release"))
                if back:
                    windows.append(_m(f"fwd{window}_back", text=back))
            else:
                for key in ("ret", "nb", "x_nb", "sec", "x_sec"):
                    windows.append(_m(
                        f"fwd{window}_{key}", status=_window_status(status), reason=status
                    ))
        pre = nz.number(row.get("pre10_ret_pct"))
        if pre is not None:
            windows.append(_m("pre10_ret", value=pre))
        builder._answer(
            builder._run_for(company, "vs_market", EVENTS_STUDY), subject, period_end,
            status="ok" if complete else "too_recent",
            reason=None if complete else "neither forward window is complete",
            measures_=windows, inputs_=reads,
        )
    builder._notes["events_rows_shared_with_the_15"] = shared


def _window_status(status: str) -> str:
    if "recent" in status or "seal" in status or "short" in status:
        return "too_recent"
    return "not_measured"


def _filing_for_events(builder, company_key: str, period_end: str, basis: str) -> str | None:
    """The filing this release was read from, when the harvest holds it under the same key."""
    return builder._filing_by_release.get((company_key, period_end, basis))


# --- breakouts ------------------------------------------------------------


def breakout_scan_answers(builder) -> None:
    """The 907 scan: its outcome group, `breakouts.csv`'s numbers, and 18 forward windows."""
    outcomes = builder.inputs.json("b907_shp")
    numbers = {
        (row["symbol"], row["breakout_date"]): row for row in builder.inputs.rows("breakouts")
    }
    cases = {
        (case["sym"], case["date"]): case
        for case in builder.inputs.json("cases").get("breakouts18", [])
    }
    outcome_source = builder._file_sources["b907_shp"]
    numbers_source = builder._file_sources["breakouts"]
    cases_source = builder._file_sources["cases"]
    matched = 0
    for row in outcomes:
        symbol, date = row["sym"], row["date"]
        company = builder.company_of(symbol)
        run = builder._run_for(company, "breakouts", SCAN_STUDY)
        reads = [("source", outcome_source)]
        measures = [_m("outcome_group", text=nz.word(row.get("group")))]
        scan = numbers.get((symbol, date))
        if scan is not None:
            matched += 1
            reads.append(("source", numbers_source))
            measures += _nums(scan, {
                "range_sessions": "range_sessions", "range_top": "range_top",
                "range_bottom": "range_bottom", "depth": "depth_pct",
                "breakout_close": "breakout_close", "volume_ratio_50d": "volume_ratio_50d",
                "gain_10s": "gain_10s_pct", "gain_20s": "gain_20s_pct",
                "max_gain_20s": "max_gain_20s_pct", "max_drawdown_20s": "max_drawdown_20s_pct",
                "sessions_after": "sessions_after_seen",
            })
            measures += _words(scan, {
                "range_start": "range_start", "range_end": "range_end",
                "failed_back": "failed_back", "rise_confirmed_5pct": "rise_confirmed_5pct",
            })
        case = cases.get((symbol, date))
        if case is not None:
            reads.append(("source", cases_source))
            measures += _nums(case, {"fail_after": "fail_after", "fail_vs_breakout": "fail_vs_b"})
            measures += _words(case, {"fail_date": "fail_date"})
            for prefix, block_key in (("from_breakout", "b"), ("from_next", "f")):
                blocks = case.get(block_key) or {}
                for window in (5, 10, 21, 42, 63):
                    block = blocks.get(str(window))
                    if not block:
                        measures.append(_m(
                            f"{prefix}_{window}_ret", status="too_recent",
                            reason="the window is cut by the study's 9 November 2026 seal",
                        ))
                        continue
                    for key in ("ret", "x_nb", "x_sec"):
                        value = nz.number(block.get(key))
                        if value is not None:
                            measures.append(_m(f"{prefix}_{window}_{key}", value=value))
        builder._answer(
            run, f"breakout/{date}", date,
            code=_scan_code(row), text=nz.word(row.get("group")),
            measures_=[m for m in measures if m[1] is not None or m[2] is not None or m[3] != "ok"],
            inputs_=reads,
        )
    builder._notes["breakouts_csv_rows_matching_an_outcome"] = matched


def _scan_code(row) -> str:
    if (row.get("good") or "").lower() == "yes":
        return "held"
    if (row.get("group") or "") == "open":
        return "open"
    return "not_held"


def long_history_answers(builder) -> None:
    """`breakouts_long.csv`: 10,750 breakouts 2014-2025, none of them one the 907 scan found."""
    source = builder._file_sources["breakouts_long"]
    collisions = 0
    for row in builder.inputs.rows("breakouts_long"):
        symbol, date = row["symbol"], row["breakout_date"]
        company = builder.company_of(symbol)
        if (company, date) in builder._breakout_subjects:
            collisions += 1
            continue
        run = builder._run_for(company, "breakouts", LONG_STUDY)
        measures = _nums(row, {
            "range_sessions": "range_sessions", "range_top": "range_top",
            "range_bottom": "range_bottom", "depth": "depth_pct",
            "breakout_close": "breakout_close", "volume_ratio_50d": "volume_ratio_50d",
            "hold21_gross": "h21_gross_pct", "hold21_net": "h21_net_pct",
            "hold21_excess": "h21_excess_pct", "nifty_over_hold21": "nifty_gross_pct",
            "trailing_stop_gross": "ts_gross_pct", "trailing_stop_net": "ts_net_pct",
            "trailing_stop_excess": "ts_excess_pct",
        })
        median = nz.number(row.get("median_value_cr_50"))
        if median is not None:
            measures.append(_m("median_value_50d", value=nz.crore_to_rupees(median)))
        measures += _words(row, {
            "range_start": "range_start", "range_end": "range_end", "held_20": "held_20",
            "rise_confirmed_5pct": "rise_confirmed_5pct", "hold21_reason": "h21_reason",
            "hold21_exit_date": "h21_exit_date", "trailing_stop_reason": "ts_reason",
            "trailing_stop_exit_date": "ts_exit_date", "corporate_actions_near": "adj_events_near",
        })
        builder._answer(
            run, f"breakout/{date}", date,
            code="held" if (row.get("held_20") or "").lower() == "yes" else "not_held",
            measures_=measures, inputs_=[("source", source)],
        )
    builder._notes["long_history_subjects_colliding_with_the_907"] = collisions


def investigation_answers(builder) -> None:
    """`summary.csv`: what each persona's gates said about 125 of the 907 breakouts."""
    source = builder._file_sources["investigation"]
    for row in builder.inputs.rows("investigation"):
        symbol, date = row["stock"], row["breakout_date"]
        company = builder.company_of(symbol)
        run = builder._run_for(company, "breakout_gates", GATES_STUDY)
        measures = _words(row, {
            "minervini_verdict": "minervini_verdict", "minervini_main_gate": "minervini_main_gate",
            "minervini_recorded": "minervini_recorded",
            "qullamaggie_verdict": "qullamaggie_verdict",
            "qullamaggie_main_gate": "qullamaggie_main_gate",
            "qullamaggie_recorded": "qullamaggie_recorded", "tori_line": "tori_line",
            "tori_grade": "tori_grade", "tori_note": "tori_note", "move_after": "move_after",
            "paper_running": "paper_running",
            "flat_base_filter": "min_flat_base_filter_ubtwo_11dec",
            "sector_list_filter": "qm_ep_sector_list",
        })
        measures += _nums(row, {"gap_open": "qm_ep_gap_open_pct"})
        builder._answer(
            run, f"breakout/{date}", date,
            code="good" if (row.get("good") or "").lower() == "yes" else "not good",
            measures_=measures, inputs_=[("source", source)],
        )
