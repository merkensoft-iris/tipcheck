"""Every number a seeded answer can report, with its label, its unit and the card it belongs to.

The store keeps measures in one long table, so a new number never needs a schema change — but it
does need a name here, because `measure.name` points at `measure_def`. That is deliberate: a
number with no definition has no unit, and a number with no unit is how a profit in lakh ends up
beside a market value in rupees, which is exactly what this load had to undo.
"""

from __future__ import annotations

# name -> (label, unit, check_id, description)
DEFS: dict[str, tuple[str, str, str, str]] = {}


def _add(check_id: str, unit: str, items: dict[str, tuple[str, str]]) -> None:
    for name, (label, description) in items.items():
        DEFS[name] = (label, unit, check_id, description)


_add("results_quality", "INR", {
    "profit": ("Profit for the quarter", "Profit after tax as the filing reports it, in rupees"),
    "profit_base": ("Profit it is measured against", "The same quarter a year earlier, else the previous quarter"),
    "revenue": ("Revenue for the quarter", "Revenue from operations as the filing reports it, in rupees"),
})
_add("results_quality", "INR_per_share", {
    "eps": ("EPS for the quarter", "Basic earnings per share as the filing reports it"),
})
_add("results_quality", "pct", {
    "profit_change": ("Profit change", "Against the base the study used"),
    "profit_yoy": ("Profit change year on year", ""),
    "profit_qoq": ("Profit change on the previous quarter", ""),
    "revenue_yoy": ("Revenue change year on year", ""),
    "revenue_qoq": ("Revenue change on the previous quarter", ""),
    "eps_yoy": ("EPS change year on year", ""),
    "eps_qoq": ("EPS change on the previous quarter", ""),
    "margin": ("Operating margin", ""),
    "other_income_share": ("Other income as a share of profit before tax", ""),
    "exceptional_share": ("Exceptional items as a share of profit", ""),
    "core_profit_yoy": ("Core profit change year on year", "The headline less other income and exceptional items"),
    "finance_cost_yoy": ("Finance cost change year on year", ""),
    "borrowings_6m": ("Borrowings change over six months", ""),
})
_add("results_quality", "pp", {
    "margin_change": ("Operating margin change", "Percentage points year on year"),
    "tax_change": ("Tax rate change", "Percentage points year on year; a lower rate flatters the headline"),
})
_add("results_quality", "count", {
    "signs_against": ("Signs against the headline", "How many of the quality checks read against the profit figure"),
})
_add("results_quality", "text", {
    "direction": ("Direction", "up, down or about the same, inside the 5% band"),
    "size": ("Size of the change", ""),
    "base_used": ("Base used", "Year on year where the same quarter exists, else the previous quarter"),
    "acceleration": ("Against the prior quarter's growth", ""),
    "revenue_agrees": ("Revenue agrees with profit", ""),
    "loss_flag": ("Loss in the quarter or its base", ""),
    "audit": ("Audit opinion", ""),
    "signs_list": ("Which signs read against", ""),
    "quarter_context": ("Quarter figures or year to date", "The harvest's own reading of what the filing reports"),
})

_add("price_reaction", "pct", {
    "reaction_return": ("Move on the reaction session", "Close of the reaction session against the last close before the release"),
    "reaction_2session": ("Move over two sessions, net of the market", ""),
    "reaction_5session": ("Move over five sessions", ""),
    "gap": ("Opening gap", ""),
    "market_move": ("The market on the reaction session", "NIFTYBEES, the studies' stand-in for the Nifty"),
    "excess_vs_market": ("Move against the market", ""),
    "sector_move": ("The sector on the reaction session", "Equal-weight move of the sector's stocks"),
    "excess_vs_sector": ("Move against the sector", ""),
    "sector_pre5": ("The sector over the five sessions before", ""),
    "runup10": ("Run-up, 10 sessions before", ""),
    "runup20": ("Run-up, 20 sessions before", ""),
    "runup60": ("Run-up, 60 sessions before", ""),
    "dist_250d_high": ("Distance from the 250-session high", ""),
    "market_breadth": ("Breadth", "Share of stocks above their own 50-day average"),
    "market_ch20": ("The market's 20-session change", ""),
})
_add("price_reaction", "count", {
    "days_to_reaction": ("Days from release to the reaction session", ""),
    "india_vix": ("India VIX", ""),
})
_add("price_reaction", "text", {
    "released_at": ("Released", "Exchange broadcast time, IST"),
    "first_session": ("First session after the release", ""),
    "reaction_session": ("Reaction session", "The session the read is taken on"),
    "timing": ("Timing of the release", "before open, during the session, after close"),
    "market_gate": ("Market gate", "Shut when the market is below its 50-day with weak breadth"),
    "market_vs_results": ("Market with or against the results", ""),
    "sector_vs_results": ("Sector with or against the results", ""),
    "series": ("Series the session traded in", "EQ, or BE when the stock was in the restricted series"),
})

_add("vs_market", "pct", {
    **{f"fwd{w}_{k}": (label, "")
       for w in (5, 10, 21, 42, 63)
       for k, label in (
           ("ret", f"Return over {w} sessions"),
           ("nb", f"The market over {w} sessions"),
           ("x_nb", f"Against the market over {w} sessions"),
           ("sec", f"The sector over {w} sessions"),
           ("x_sec", f"Against the sector over {w} sessions"),
       )},
    "pre10_ret": ("Return over the ten sessions before", ""),
    "pre10_x_nb": ("Against the market over the ten sessions before", ""),
    "pre10_x_sec": ("Against the sector over the ten sessions before", ""),
})
_add("vs_market", "text", {
    **{f"fwd{w}_end": (f"Last session of the {w}-session window", "") for w in (5, 10, 21, 42, 63)},
    **{f"fwd{w}_back": (f"Back to the pre-release price within {w} sessions", "") for w in (21, 63)},
})

_add("valuation", "x", {
    "pe": ("Trailing P/E", "Market value over the trailing twelve months' profit"),
    "pb": ("P/B", ""),
    "ev_ebitda": ("EV / EBITDA", ""),
    "pe_vs_own_median": ("P/E against its own median", "The company's own history, not the sector's"),
    "pe_vs_sector": ("P/E against the sector", ""),
})
_add("valuation", "INR", {
    "market_value": ("Market value", ""),
    "price": ("Close used", ""),
    "ttm_profit": ("Trailing twelve months' profit", ""),
})
_add("valuation", "shares", {
    "shares": ("Shares in issue", "From the shareholding filing as of the price date, moved by any split or bonus since"),
})
_add("valuation", "text", {
    "price_date": ("Date of the close used", ""),
    "shares_source": ("Where the share count came from", ""),
})

_add("balance_sheet", "x", {
    "de": ("Borrowings over equity", ""),
    "ocf_vs_pat": ("Operating cash flow against profit", "Year to date"),
})
_add("balance_sheet", "INR", {
    "fcf": ("Free cash flow", "Year to date"),
})
_add("balance_sheet", "pp", {
    "de_change": ("Borrowings over equity, change over a year", ""),
    "receivables_gap": ("Receivables growth ahead of sales growth", ""),
})
_add("balance_sheet", "pct", {
    "goodwill_share": ("Goodwill as a share of assets", ""),
})
_add("balance_sheet", "text", {
    "fcf_positive": ("Free cash flow positive", ""),
    "balance_sheet_quarter": ("Balance sheet read from", "The quarter whose balance sheet the figures come from"),
})

_add("breakouts", "count", {
    "range_sessions": ("Sessions in the base", ""),
    "sessions_after": ("Sessions seen after the breakout", ""),
    "fail_after": ("Sessions until it fell back", ""),
})
_add("breakouts", "INR", {
    "range_top": ("Top of the base", ""),
    "range_bottom": ("Bottom of the base", ""),
    "breakout_close": ("Close on the breakout session", ""),
})
_add("breakouts", "pct", {
    "depth": ("Depth of the base", "Top to bottom, as a share of the bottom"),
    "gain_10s": ("Gain by session 10", ""),
    "gain_20s": ("Gain by session 20", ""),
    "max_gain_20s": ("Best gain within 20 sessions", ""),
    "max_drawdown_20s": ("Worst fall within 20 sessions", ""),
    "fail_vs_breakout": ("Move when it fell back into the range", ""),
    "hold21_gross": ("Return holding 21 sessions", ""),
    "hold21_net": ("Return holding 21 sessions, after costs", ""),
    "hold21_excess": ("Against the Nifty, holding 21 sessions", ""),
    "nifty_over_hold21": ("The Nifty over the same 21 sessions", ""),
    "trailing_stop_gross": ("Return on a trailing stop", ""),
    "trailing_stop_net": ("Return on a trailing stop, after costs", ""),
    "trailing_stop_excess": ("Against the Nifty on a trailing stop", ""),
    **{f"from_breakout_{w}_{k}": (label, "")
       for w in (5, 10, 21, 42, 63)
       for k, label in (
           ("ret", f"Return over {w} sessions from the breakout"),
           ("x_nb", f"Against the market over {w} sessions from the breakout"),
           ("x_sec", f"Against the sector over {w} sessions from the breakout"),
       )},
    **{f"from_next_{w}_{k}": (label, "")
       for w in (5, 10, 21, 42, 63)
       for k, label in (
           ("ret", f"Return over {w} sessions from the session after"),
           ("x_nb", f"Against the market over {w} sessions from the session after"),
           ("x_sec", f"Against the sector over {w} sessions from the session after"),
       )},
})
_add("breakouts", "x", {
    "volume_ratio_50d": ("Volume against its 50-day average", ""),
})
_add("breakouts", "INR", {
    "median_value_50d": ("Median traded value, 50 sessions", "Rupees; the file reports crore"),
})
_add("breakouts", "text", {
    "outcome_group": ("What happened after", ""),
    "range_start": ("Base began", ""),
    "range_end": ("Base ended", ""),
    "failed_back": ("Fell back into the range", ""),
    "rise_confirmed_5pct": ("Rose 5% first", ""),
    "held_20": ("Held 20 sessions", ""),
    "fail_date": ("Date it fell back", ""),
    "hold21_reason": ("Why the 21-session hold ended", ""),
    "hold21_exit_date": ("Exit date, 21-session hold", ""),
    "trailing_stop_reason": ("Why the trailing stop ended", ""),
    "trailing_stop_exit_date": ("Exit date, trailing stop", ""),
    "corporate_actions_near": ("Corporate actions near the window", ""),
})

_add("breakout_gates", "text", {
    "minervini_verdict": ("Minervini", ""),
    "minervini_main_gate": ("Minervini's binding gate", ""),
    "minervini_recorded": ("Minervini recorded it", ""),
    "qullamaggie_verdict": ("Qullamaggie", ""),
    "qullamaggie_main_gate": ("Qullamaggie's binding gate", ""),
    "qullamaggie_recorded": ("Qullamaggie recorded it", ""),
    "tori_line": ("Tori line", ""),
    "tori_grade": ("Tori grade", ""),
    "tori_note": ("Tori note", ""),
    "move_after": ("What the price did after", ""),
    "paper_running": ("Paper records", ""),
    "flat_base_filter": ("Flat-base filter", ""),
    "sector_list_filter": ("Sector list filter", ""),
})
_add("breakout_gates", "pct", {
    "gap_open": ("Opening gap on the breakout", ""),
})

_add("risks_news", "count", {
    "news_items": ("Items in the window", ""),
})
_add("risks_news", "text", {
    "window_from": ("Window from", ""),
    "window_to": ("Window to", ""),
    "coverage": ("News coverage over the window", ""),
    "deal_coverage": ("Block and bulk deal coverage", ""),
    "categories": ("What the items were about", ""),
})
_add("shareholding", "pct", {
    "promoter_pct": ("Promoters' holding", ""),
    "encumbered_pct_of_promoter": (
        "Encumbered (pledged or otherwise), as a share of the promoters' holding",
        "Every promoter share the filing reports as encumbered: pledged, under a non-disposal undertaking or otherwise, not the pledge alone",
    ),
    "encumbered_pct_of_all": (
        "Encumbered (pledged or otherwise), as a share of all shares",
        "Every promoter share the filing reports as encumbered: pledged, under a non-disposal undertaking or otherwise, not the pledge alone",
    ),
})
_add("shareholding", "pp", {
    "promoter_change": ("Promoters' holding, change on the previous filing", ""),
    "encumbered_change": (
        "Encumbered share of all shares, change on the previous filing",
        "The change in encumbered_pct_of_all: pledged, non-disposal undertaking and other encumbrance together",
    ),
})


def rows() -> list[dict[str, object]]:
    return [
        {
            "name": name,
            "label": label,
            "unit": unit,
            "check_id": check_id,
            "description": description or None,
        }
        for name, (label, unit, check_id, description) in sorted(DEFS.items())
    ]
