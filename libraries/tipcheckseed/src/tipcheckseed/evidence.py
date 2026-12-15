"""The dated "what this has meant before" pack.

Every line is a finding the fleet's studies already published, with the file and line it was read
off, the universe it was measured over and how many cases stand behind it. Nothing here is
computed: a card shows the line that applies to what it found, and the line says plainly how often
that has meant anything.

The pack is versioned (`pack_version`), because these rates are a dated measurement rather than a
truth. When the harness can regenerate them from its own runs, a new pack version replaces this
one and the old lines stay readable beside the answers that were shown with them.
"""

from __future__ import annotations

_P550 = "550 stocks, 2018-2026"
_P15 = "15 stocks, 2018-2026"
_LONG = "NSE, 2014-2025"

# (evidence_id, check_id, applies_when, statement, rate, n, base_rate, universe, study_id, source_ref)
LINES: tuple[tuple, ...] = (
    (
        "rq-no-signs", "results_quality", "signs_against=0",
        "With no sign against the headline, price followed a profit-up quarter 37% of the time and "
        "opposed it 25%.",
        0.37, 1247, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:31",
    ),
    (
        "rq-one-sign", "results_quality", "signs_against=1",
        "With one sign against the headline, price followed a profit-up quarter 32% of the time and "
        "opposed it 29%.",
        0.32, 712, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:32",
    ),
    (
        "rq-two-signs", "results_quality", "signs_against>=2",
        "With two or more signs against the headline, price followed a profit-up quarter 26% of the "
        "time and opposed it 34%.",
        0.26, 355, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:33",
    ),
    (
        "pr-base-rate", "price_reaction", "any",
        "Across 3,152 judged releases, price followed the results 36% of the time, ignored them 39% "
        "and opposed them 25%.",
        0.36, 3152, 0.36, _P550, "results-reaction-18-v3", "results-reaction-18-v3/answer.md:9",
    ),
    (
        "pr-sector-with", "price_reaction", "sector_vs_results=with the results",
        "When the sector moved with the results that day, price followed 53% of the time and opposed "
        "14%.",
        0.53, 559, 0.36, _P550, "results-reaction-18-v3", "results-reaction-18-v3/answer.md:11",
    ),
    (
        "pr-sector-against", "price_reaction", "sector_vs_results=against the results",
        "When the sector moved against the results that day, price followed 23% of the time and "
        "opposed 40%.",
        0.23, 562, 0.36, _P550, "results-reaction-18-v3", "results-reaction-18-v3/answer.md:12",
    ),
    (
        "pr-nothing-before", "price_reaction", "any",
        "Nothing knowable before the release separated the releases price followed from the ones it "
        "opposed; the one clear difference was what the sector and the market did on the reaction "
        "day itself.",
        None, 3152, None, _P550, "results-reaction-18-v3", "results-reaction-18-v3/answer.md:5",
    ),
    (
        "shp-pledge-heavy", "shareholding", "encumbered_pct_of_promoter>=25",
        "When promoters had pledged a quarter or more of their holding, price followed a profit-up "
        "quarter 24% of the time, against 34% with no pledge.",
        0.24, 118, 0.34, _P550, "results-reaction-18-v5", "results-reaction-18-v5/answer.md:94",
    ),
    (
        "shp-pledge-band", "shareholding", "encumbered_pct_of_promoter 10-25",
        "In the 10-25% pledge band, price followed a profit-up quarter 39% of the time.",
        0.39, 119, 0.34, _P550, "results-reaction-18-v5", "results-reaction-18-v5/answer.md:93",
    ),
    (
        "shp-promoter-no-signal", "shareholding", "any",
        "Promoter holding and its change did not separate the releases price followed from the ones "
        "it ignored or opposed, for the 15 stocks or the 550.",
        None, 3152, None, _P550, "results-reaction-18-v5", "results-reaction-18-v5/answer.md:13",
    ),
    (
        "bo-held", "breakouts", "any",
        "Only 26% of breakouts held: in 74% the price closed back at or below the old range top "
        "within 20 sessions.",
        0.26, 10750, 0.26, _LONG, "breakout-long-history", "breakout-long-history/answer.md:14",
    ),
    (
        "bo-vs-nifty", "breakouts", "any",
        "Against the Nifty 50, a breakout made +0.12% a trade over 21 sessions, give or take 0.48% - "
        "an edge somewhere between -0.4% and +0.6%.",
        None, 10750, None, _LONG, "breakout-long-history", "breakout-long-history/answer.md:15",
    ),
    (
        "bo-vs-average-stock", "breakouts", "any",
        "Against the average liquid stock bought at the same close and held as long, breakouts did "
        "-0.06% before costs, and lose about 0.3% a trade after them.",
        None, 10750, None, _LONG, "breakout-long-history", "breakout-long-history/answer.md:16",
    ),
    (
        "bo-nifty-rising", "breakouts", "market_gate=open",
        "When the Nifty was rising - above its 50-day average and higher than 20 sessions before - "
        "breakouts beat it by +0.31%, give or take 0.55%.",
        None, 10750, None, _LONG, "breakout-long-history", "breakout-long-history/answer.md:18",
    ),
    (
        "vm-good-opposed-21", "vs_market", "code=opposed,direction=up",
        "Of the good quarters price opposed, 27% were back to their pre-release close within a "
        "month, and they did about 0.8 points worse than the market.",
        0.27, 523, None, _P550, "results-reaction-18-v4-forward",
        "results-reaction-18-v4-forward/answer-forward.md:28",
    ),
    (
        "vm-good-opposed-63", "vs_market", "code=opposed,direction=up",
        "Over three months, 43% were back to their pre-release close, and they caught up with the "
        "market but not with their sector.",
        0.43, 494, None, _P550, "results-reaction-18-v4-forward",
        "results-reaction-18-v4-forward/answer-forward.md:29",
    ),
    (
        "vm-good-opposed-15", "vs_market", "code=opposed,direction=up",
        "The 15 stocks did better - a third back after a month - but that is 18 cases.",
        0.33, 18, None, _P15, "results-reaction-18-v4-forward",
        "results-reaction-18-v4-forward/answer-forward.md:30",
    ),
    (
        "val-pe", "valuation", "pe",
        "Trailing P/E did not separate: price followed between 33% and 37% of profit-up quarters "
        "across every P/E bucket.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:90",
    ),
    (
        "val-pe-own", "valuation", "pe_vs_own_median",
        "P/E against the stock's own history did not separate either: 34% to 38% across the buckets.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:91",
    ),
    (
        "val-pb", "valuation", "pb",
        "P/B did not separate: 35% to 39% across the buckets.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:93",
    ),
    (
        "val-ev-ebitda", "valuation", "ev_ebitda",
        "EV/EBITDA did not separate: 35% to 39% across the buckets.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:94",
    ),
    (
        "bs-ocf", "balance_sheet", "ocf_vs_pat",
        "Operating cash flow against profit did not separate: 32% to 37% across the buckets.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:68",
    ),
    (
        "bs-fcf", "balance_sheet", "fcf",
        "The sign of free cash flow did not separate: 33% to 36% across the buckets.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:69",
    ),
    (
        "bs-de", "balance_sheet", "de",
        "Borrowings over equity did not separate: 32% to 36% across the buckets.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:70",
    ),
    (
        "bs-receivables", "balance_sheet", "receivables_gap",
        "Receivables growing faster than sales did not separate: 34% to 38% across the buckets.",
        None, 3152, 0.36, _P550, "results-reaction-18-v4", "results-reaction-18-v4/answer.md:72",
    ),
    (
        "news-bad-item", "risks_news", "code=flagged",
        "In the one quarter with news coverage, a bad item in the window went with price following "
        "36% of the time and opposing 26%, against 34% and 32% with none.",
        0.36, 47, 0.34, "550 stocks, Sep-2026 quarter", "results-reaction-18-v4",
        "results-reaction-18-v4/answer.md:118",
    ),
    (
        "news-coverage", "risks_news", "any",
        "Only the September 2026 quarter can be read: every earlier release has no news coverage at "
        "all, and none was fetched.",
        None, 407, None, "550 stocks, Sep-2026 quarter", "results-reaction-18-v4",
        "results-reaction-18-v4/answer.md:114",
    ),
    (
        "gates-blocked", "breakout_gates", "any",
        "Of 125 investigated breakouts, each persona's gates were read against the same session, so "
        "a blocked verdict names the one gate that bound rather than a score.",
        None, 125, None, "61 stocks, May-Nov 2026", "breakout-investigation-62",
        "breakout-investigation-62/report.md:78",
    ),
)

# The lessons the catalogue records, which apply to every card rather than one finding.
LESSONS: tuple[tuple[str, str], ...] = (
    ("lesson-price-basis", "A price series says which basis it is on; a number read off the wrong "
     "basis is wrong by exactly a split."),
    ("lesson-benchmark", "NIFTYBEES stands in for the Nifty throughout the studies, so a comparison "
     "against 'the market' is against that ETF's own closes."),
    ("lesson-costs", "A return quoted after costs and one quoted before them differ by about 0.3% a "
     "trade, which is the whole of several findings."),
    ("lesson-lookahead", "A column named LOOKAHEAD was computed with information the date did not "
     "have, and is never a signal."),
    ("lesson-seal", "A window cut by a study's seal is incomplete, not zero, and is left out of "
     "every rate rather than counted as a loss."),
    ("lesson-missing", "A missing figure says which kind of missing it is; nothing in these studies "
     "reads a gap as 0."),
    ("lesson-one-answer", "Where two files answer the same subject, one is current and the other is "
     "checked against it, so a disagreement is found rather than averaged away."),
)


def rows(pack_version: str) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for (
        evidence_id, check_id, applies_when, statement, rate, n, base_rate, universe, study_id,
        source_ref,
    ) in LINES:
        out.append({
            "evidence_id": evidence_id, "check_id": check_id, "applies_when": applies_when,
            "statement": statement, "rate": rate, "n": n, "base_rate": base_rate,
            "universe": universe, "study_id": study_id, "source_ref": source_ref,
            "pack_version": pack_version,
        })
    for evidence_id, statement in LESSONS:
        out.append({
            "evidence_id": evidence_id, "check_id": "data_checks", "applies_when": "any",
            "statement": statement, "rate": None, "n": None, "base_rate": None,
            "universe": "every study in the catalogue", "study_id": "catalogue-spec-and-lessons",
            "source_ref": "catalogue-spec-and-lessons.md", "pack_version": pack_version,
        })
    return out
