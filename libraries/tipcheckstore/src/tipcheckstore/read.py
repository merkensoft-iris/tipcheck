"""The read side: what the screens ask the store, as plain functions.

Nothing here writes. Each card reads the *current* answer for every subject of its check, plus
the latest run for its header and the History control inside it, as the captain asked: "always
show the latest run, with history within it to navigate further".

Two kinds of number live in TipCheck, and the split is deliberate (docs/store.md "What is cached
and what is recomputed"): a check's answers are **stored**, and the tallies over them are computed
**here, at read time**, because the counting rule is a product decision that must stay visible —
whether the breakout's own release counts flips PVRINOX's verdict.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .migrate import schema_meta
from .quarter import quarter_figures

CARDS = (
    "results_quality",
    "price_reaction",
    "shareholding",
    "breakouts",
    "vs_market",
    "valuation",
    "balance_sheet",
    "risks_news",
)
"""The eight cards of the report, in the order they are shown."""


# --- picking a company ----------------------------------------------------


def find_company(conn: sqlite3.Connection, text: str) -> list[sqlite3.Row]:
    """Companies whose symbol, ISIN or name starts with `text` — the "pick a company" screen.

    Aliases are dated, so an old symbol still finds the company: PVR finds PVRINOX, and either of
    NAZARA's two ISINs finds NAZARA. A company is listed once however many of its aliases match.
    """
    needle = text.strip().upper()
    return conn.execute(
        "SELECT c.company_id, c.display_name, c.sector, c.industry,"
        "       min(a.kind || ':' || a.value) AS matched"
        "  FROM company c JOIN company_alias a USING (company_id)"
        " WHERE upper(a.value) LIKE ? ESCAPE '\\'"
        " GROUP BY c.company_id, c.display_name, c.sector, c.industry"
        " ORDER BY (upper(c.display_name) = ?) DESC, c.display_name",
        (needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", needle),
    ).fetchall()


def company_aliases(conn: sqlite3.Connection, company_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT kind, value, valid_from, valid_to FROM company_alias WHERE company_id = ?"
        " ORDER BY kind, ifnull(valid_from, ''), value",
        (company_id,),
    ).fetchall()


# --- the run log: the latest run, and the history inside the card ---------


def latest_run(conn: sqlite3.Connection, company_id: int, check_id: str) -> sqlite3.Row | None:
    """The newest run for this company and check — the card's header line."""
    return conn.execute(
        "SELECT * FROM latest_run WHERE company_id = ? AND check_id = ?", (company_id, check_id)
    ).fetchone()


def latest_runs(conn: sqlite3.Connection, company_id: int) -> dict[str, sqlite3.Row]:
    """Every card's latest run in one query, for the report page's eight headers."""
    return {
        row["check_id"]: row
        for row in conn.execute(
            "SELECT * FROM latest_run WHERE company_id = ? ORDER BY check_id", (company_id,)
        )
    }


def history(conn: sqlite3.Connection, company_id: int, check_id: str) -> list[dict[str, Any]]:
    """The History control: every run for this company and check, newest first.

    Each run carries the answers it changed and, for an answer kept under one of the three named
    reasons, the prior answer beside the current one with why it changed. An answer overwritten
    under rule 4 shows the event but not the old placeholder, which was only "not yet".
    """
    runs = conn.execute(
        "SELECT * FROM check_run WHERE company_id = ? AND check_id = ? ORDER BY run_id DESC",
        (company_id, check_id),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for run in runs:
        changed = conn.execute(
            "SELECT subject, subject_date, code, status, reason, version, computed_at"
            "  FROM result WHERE run_id = ? ORDER BY ifnull(subject_date, ''), subject",
            (run["run_id"],),
        ).fetchall()
        kept = [
            dict(
                row,
                measures=json.loads(row["measures"]),
                inputs=json.loads(row["inputs"]),
                corrections=json.loads(row["corrections"]),
            )
            for row in conn.execute(
                "SELECT s.*, r.subject, r.subject_date, r.code AS current_code,"
                "       r.status AS current_status"
                "  FROM result_superseded s JOIN result r USING (result_id)"
                " WHERE s.replaced_by_run = ? ORDER BY r.subject",
                (run["run_id"],),
            )
        ]
        out.append({"run": run, "changed": changed, "kept": kept})
    return out


def lineage(conn: sqlite3.Connection, result_id: int) -> list[sqlite3.Row]:
    """"Where every number comes from": the sources and filings behind one answer."""
    return conn.execute(
        "SELECT i.kind, i.ref,"
        "       coalesce(s.kind, fs.kind, ps.vendor)   AS source_kind,"
        "       coalesce(s.locator, fs.locator, ps.instrument_key) AS locator,"
        "       coalesce(s.sha256, fs.sha256)          AS sha256,"
        "       coalesce(s.outcome, fs.outcome)        AS outcome"
        "  FROM result_input i"
        "  LEFT JOIN source s ON i.kind = 'source' AND s.source_id = i.ref"
        "  LEFT JOIN filing f ON i.kind = 'filing' AND f.filing_id = i.ref"
        "  LEFT JOIN source fs ON fs.source_id = f.source_id"
        "  LEFT JOIN price_series ps ON i.kind = 'series' AND ps.series_id = i.ref"
        " WHERE i.result_id = ? ORDER BY i.kind, i.ref",
        (result_id,),
    ).fetchall()


def corrections(conn: sqlite3.Connection, result_id: int) -> list[sqlite3.Row]:
    """"Corrected at import": what the one-time load changed about this answer, and why."""
    return conn.execute(
        "SELECT * FROM import_correction WHERE result_id = ? ORDER BY name", (result_id,)
    ).fetchall()


# --- the answers behind a card -------------------------------------------


def answers(
    conn: sqlite3.Connection, company_id: int, check_id: str, *, subject_like: str | None = None
) -> list[dict[str, Any]]:
    """Every current answer of one check for one company, each with its measures."""
    where = "WHERE company_id = ? AND check_id = ?"
    args: list[Any] = [company_id, check_id]
    if subject_like is not None:
        where += " AND subject LIKE ?"
        args.append(subject_like)
    rows = conn.execute(
        f"SELECT * FROM result {where} ORDER BY ifnull(subject_date, ''), subject", args
    ).fetchall()
    out = []
    for row in rows:
        measures = {
            m["name"]: m
            for m in conn.execute(
                "SELECT name, value, text, status, reason FROM measure WHERE result_id = ?"
                " ORDER BY name",
                (row["result_id"],),
            )
        }
        out.append({"result": row, "measures": measures})
    return out


def measure_values(
    conn: sqlite3.Connection, company_id: int, check_id: str, name: str
) -> list[sqlite3.Row]:
    """One measure across every subject of a check — the series a tally or a chart reads."""
    return conn.execute(
        "SELECT r.subject, r.subject_date, m.value, m.text, m.status, m.reason"
        "  FROM result r JOIN measure m USING (result_id)"
        " WHERE r.company_id = ? AND r.check_id = ? AND m.name = ?"
        " ORDER BY ifnull(r.subject_date, ''), r.subject",
        (company_id, check_id, name),
    ).fetchall()


# --- "what this has meant before": the evidence pack ---------------------

CARD_LINES = {
    "shareholding": "shp-promoter-no-signal",
    "breakouts": "bo-held",
    "vs_market": "vm-good-opposed-21",
    "risks_news": "news-bad-item",
}
"""The line a card shows until its own check picks the one for its finding, as results quality,
shareholding, the valuation and the balance sheet do: the study's plain answer for the card as a whole."""


def evidence_pack(conn: sqlite3.Connection) -> dict[str, str | None]:
    """Which evidence pack the store holds, and the date it was measured (`evidence.load_pack`)."""
    return {
        "version": schema_meta(conn, "evidence_pack"),
        "dated": schema_meta(conn, "evidence_pack_dated"),
    }


def evidence_line(conn: sqlite3.Connection, evidence_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM evidence WHERE evidence_id = ?", (evidence_id,)).fetchone()


def meant_before(
    conn: sqlite3.Connection,
    evidence_id: str | None,
    *,
    against: str | None = None,
    none_because: str | None = None,
) -> dict[str, Any]:
    """One card's "what this has meant before": the pack's line, the line it is read against, and
    the pack's version and date. With no line, `none_because` says why none applies."""
    line = evidence_line(conn, evidence_id) if evidence_id else None
    if evidence_id and line is None:
        none_because = f"the evidence pack in this store has no line {evidence_id!r}"
    return {
        "line": line,
        "against": evidence_line(conn, against) if line is not None and against else None,
        "none_because": None if line is not None else none_because,
        "pack": evidence_pack(conn),
    }


def results_quality_meant_before(conn: sqlite3.Connection, latest: dict[str, Any] | None) -> dict[str, Any]:
    """The line for the latest quarter's finding. The study measured the signs underneath only on
    quarters whose profit rose (results-reaction-18-v4 section 1), so a quarter that fell, stayed
    about the same or was not judged has no line, and says so."""
    if latest is None:
        return meant_before(conn, None, none_because="there is no quarter to read")
    result, measures = latest["result"], latest["measures"]
    direction = result["code"] if result["status"] == "ok" else None
    if direction is None:
        return meant_before(conn, None, none_because="the latest quarter is not judged, so no finding has a line")
    if direction != "up":
        words = "fell" if direction == "down" else "stayed about the same"
        return meant_before(
            conn, None,
            none_because=f"the studies measured the signs underneath only on quarters whose profit rose; "
            f"this one {words}",
        )
    signs = measures.get("signs_against")
    if signs is None or signs["status"] != "ok" or signs["value"] is None:
        why = signs["reason"] if signs is not None and signs["reason"] else "they were not measured"
        return meant_before(conn, None, none_because=f"the signs underneath are not known for this quarter: {why}")
    count = int(signs["value"])
    if count == 0:
        return meant_before(conn, "rq-no-signs")
    return meant_before(conn, "rq-one-sign" if count == 1 else "rq-two-signs", against="rq-no-signs")


def price_reaction_meant_before(conn: sqlite3.Connection, judged: dict[str, Any] | None) -> dict[str, Any]:
    """The line for the latest judged release: what the studies found when the sector moved with the
    results that day, or against them, beside how price took results as a whole. That base rate alone
    where the sector stood about still, is not known, or nothing is judged."""
    sector = judged["measures"].get("sector_vs_results") if judged else None
    line = {"with the results": "pr-sector-with", "against the results": "pr-sector-against"}.get(
        sector["text"] if sector is not None and sector["status"] == "ok" else None)
    return meant_before(conn, line, against="pr-base-rate") if line else meant_before(conn, "pr-base-rate")


def balance_sheet_meant_before(conn: sqlite3.Connection, latest: dict[str, Any] | None) -> dict[str, Any]:
    """The line for the card's finding, borrowings over equity at the latest release (`bs-de`, with
    the cases behind it). Where that is not known for the latest release (a bank, no borrowings line,
    equity not positive), no line applies, and it says why."""
    if latest is None:
        return meant_before(conn, None, none_because="there is no release to read")
    de = latest["measures"].get("de")
    if de is None or de["status"] != "ok" or de["value"] is None:
        why = de["reason"] if de is not None and de["reason"] else "it was not measured"
        return meant_before(
            conn, None, none_because=f"borrowings over equity is not known for the latest release: {why}")
    return meant_before(conn, "bs-de")


def valuation_meant_before(conn: sqlite3.Connection, latest: dict[str, Any] | None) -> dict[str, Any]:
    """The line for the card's finding, the trailing P/E at the latest release (`val-pe`, with the
    cases behind it). The study bucketed positive P/Es only, so where the latest release has none (a
    loss over the year, the price or a quarter missing, held back), no line applies, and it says why."""
    if latest is None:
        return meant_before(conn, None, none_because="there is no release to value")
    pe = latest["measures"].get("pe")
    if pe is None or pe["status"] != "ok" or pe["value"] is None:
        why = (pe["reason"] if pe is not None and pe["reason"] else latest["result"]["reason"]) or "it was not measured"
        return meant_before(conn, None, none_because=f"the latest release has no P/E: {why}")
    return meant_before(conn, "val-pe")


def shareholding_meant_before(conn: sqlite3.Connection, pledged_pct_of_promoter: float | None) -> dict[str, Any]:
    """The line for the latest quarter's pledge. The study measured two pledge bands, a quarter or
    more of the promoters' holding and 10-25% (results-reaction-18-v5); below 10%, or with no pledge
    read, the line is the promoters' holding's own, which holds whatever the pledge."""
    if pledged_pct_of_promoter is not None and pledged_pct_of_promoter >= 25:
        return meant_before(conn, "shp-pledge-heavy")
    if pledged_pct_of_promoter is not None and pledged_pct_of_promoter >= 10:
        return meant_before(conn, "shp-pledge-band")
    return meant_before(conn, CARD_LINES["shareholding"])


# --- the eight cards ------------------------------------------------------


@dataclass(frozen=True)
class Tally:
    """A read-time count over stored answers, with the rule that produced it in words."""

    counts: dict[str, int]
    total: int
    rule: str


def card_results_quality(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """Card 1: the latest quarter's figures, and the signs underneath them.

    Where the filing reports only a longer period, the quarter's figures say so (`quarter.py`); a
    figure the answer itself holds always stands.
    """
    rows = answers(conn, company_id, "results_quality", subject_like="release/%")
    quarters = quarter_figures(conn, company_id)
    for row in rows:
        row["measures"] = {**quarters.get(row["result"]["subject"], {}), **row["measures"]}
    latest = rows[-1] if rows else None
    return {
        "latest": latest,
        "releases": rows,
        "run": latest_run(conn, company_id, "results_quality"),
        "meant_before": results_quality_meant_before(conn, latest),
    }


def card_price_reaction(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """Card 2: how the price took past results — the tally the screen shows.

    Counted here, not stored: Phase 1 found that whether the breakout's own release counts flips
    PVRINOX's verdict, so the counting rule is one visible query rather than a stored number.

    `latest` is the latest release with a move, whose figures the card shows, and `app` and `studies`
    count the releases whose answer is the app's own and those that are still the studies'.
    """
    rows = answers(conn, company_id, "price_reaction", subject_like="release/%")
    priced = [row for row in rows if row["result"]["status"] == "ok"]
    studies = _still_the_studies(conn, company_id, "price_reaction", rows)
    counts: dict[str, int] = {}
    judged = 0
    for row in rows:
        result = row["result"]
        if result["status"] != "ok":
            continue
        judged += 1
        counts[result["code"] or "not judged"] = counts.get(result["code"] or "not judged", 0) + 1
    return {
        "releases": rows,
        "tally": Tally(counts, judged, "every priced release with a read, the breakout's own included"),
        "latest": priced[-1] if priced else None,
        "app": len(rows) - studies,
        "studies": studies,
        "run": latest_run(conn, company_id, "price_reaction"),
        "meant_before": price_reaction_meant_before(
            conn, next((row for row in reversed(priced) if row["result"]["code"]), None)),
    }


def _still_the_studies(conn: sqlite3.Connection, company_id: int, check_id: str, rows: Sequence[dict[str, Any]]) -> int:
    """How many of these current answers an import wrote and no run of the app's has replaced."""
    imported = {row["run_id"] for row in conn.execute(
        "SELECT run_id FROM check_run WHERE company_id = ? AND check_id = ? AND origin = 'study_import'",
        (company_id, check_id))}
    return sum(1 for row in rows if row["result"]["run_id"] in imported)


def card_shareholding(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """Card 3: promoters and pledges, read from the filings themselves.

    Keyed on the listing's own quarter label, as Phase 1 read it: keyed on the XBRL `as_of`
    instead, NAZARA's 12 October event filing (32.00%) displaces the quarter-end one (33.98%).
    """
    rows = conn.execute(
        "SELECT f.filing_id, f.period_end, f.broadcast_at, f.revision, s.*"
        "  FROM filing f JOIN shareholding s USING (filing_id)"
        " WHERE f.company_id = ? AND f.kind = 'shareholding'"
        " ORDER BY f.period_end, f.broadcast_at",
        (company_id,),
    ).fetchall()
    quarter_ends = [r for r in rows if _is_quarter_end(r["period_end"])]
    latest = quarter_ends[-1] if quarter_ends else None
    previous = quarter_ends[-2] if len(quarter_ends) > 1 else None
    pledged = _pct(latest, "enc_shares", "promoter_shares") if latest else None
    return {
        "filings": rows,
        "latest": latest,
        "previous": previous,
        "pledged_pct_of_promoter": pledged,
        "pledged_pct_of_all": _pct(latest, "enc_shares", "total_shares") if latest else None,
        "promoter_change_pp": (
            None
            if latest is None or previous is None
            or latest["promoter_pct"] is None or previous["promoter_pct"] is None
            else latest["promoter_pct"] - previous["promoter_pct"]
        ),
        "run": latest_run(conn, company_id, "shareholding"),
        "meant_before": shareholding_meant_before(conn, pledged) if latest else meant_before(
            conn, None, none_because="there is no quarter-end shareholding filing to read"),
    }


CHART_SESSIONS = 120
CHART_BEFORE_BASE = 20


def card_breakouts(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """Card 4: where the stock stands against its last base, the chart of it, and how many breakouts held.

    Once the app has run the check, `state` is its answer for the company and the counts are over the
    breakouts it found; the studies' answers it did not write over are counted apart, in `earlier`.
    Until then `state` is None and the counts are over the studies' answers. A breakout is counted as
    held or not only when its 20 sessions are in: an `open` one is neither.
    """
    rows = answers(conn, company_id, "breakouts", subject_like="breakout/%")
    state = next(iter(answers(conn, company_id, "breakouts", subject_like="company")), None)
    earlier: list[dict[str, Any]] = []
    if state is not None:
        imported = {r["run_id"] for r in conn.execute(
            "SELECT run_id FROM check_run WHERE company_id = ? AND check_id = 'breakouts'"
            " AND origin = 'study_import'", (company_id,))}
        earlier = [row for row in rows if row["result"]["run_id"] in imported]
        rows = [row for row in rows if row["result"]["run_id"] not in imported and row["result"]["status"] == "ok"]
    codes = [row["result"]["code"] for row in rows]
    thin = state is not None and state["result"]["status"] == "not_applicable"
    not_covered = (
        "the study covered only stocks trading Rs 10 crore or more a session, and this one trades less" if thin else None
    )
    return {
        "breakouts": rows,
        "count": len(rows),
        "held": codes.count("held"),
        "finished": len(rows) if state is None else codes.count("held") + codes.count("not_held"),
        "open": codes.count("open"),
        "earlier": {"count": len(earlier), "held": sum(1 for row in earlier if row["result"]["code"] == "held")},
        "state": state,
        "chart": None if state is None else _breakout_chart(conn, state, rows),
        "run": latest_run(conn, company_id, "breakouts"),
        "meant_before": meant_before(conn, None if thin else CARD_LINES["breakouts"], none_because=not_covered),
        "no_edge": None if thin else evidence_line(conn, "bo-vs-average-stock"),
    }


def _breakout_chart(
    conn: sqlite3.Connection, state: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The closes behind the state, from the very price series it read and no later than it read, with
    the base's top and bottom and the breakout to mark on them."""
    result, measures = state["result"], state["measures"]
    series = conn.execute(
        "SELECT ref FROM result_input WHERE result_id = ? AND kind = 'series'", (result["result_id"],)
    ).fetchone()
    if series is None:
        return None
    base = None
    if "range_start" in measures:
        base = {
            "start": measures["range_start"]["text"], "end": measures["range_end"]["text"],
            "top": measures["range_top"]["value"], "bottom": measures["range_bottom"]["value"],
        }
    closes = conn.execute(
        "SELECT session_date AS day, close FROM price_bar WHERE series_id = ? AND session_date <= ?"
        " AND close > 0 ORDER BY session_date", (series["ref"], result["subject_date"]),
    ).fetchall()
    first = max(0, len(closes) - CHART_SESSIONS)
    if base is not None:
        began = next((i for i, row in enumerate(closes) if row["day"] >= base["start"]), first)
        first = max(0, min(first, began - CHART_BEFORE_BASE))
    latest = rows[-1] if rows and result["code"] in ("holding", "fell_back") else None
    fail = latest["measures"].get("fail_date") if latest else None
    return {
        "closes": [dict(row) for row in closes[first:]],
        "base": base,
        "breakout": latest["result"]["subject_date"] if latest else None,
        "fell_back": fail["text"] if fail is not None else None,
    }


MARKETS = ("nb", "sec", "avg", "med")
"""What a stock is read against, as the measures spell it: the Nifty, its sector's index, the average
stock and the median stock bought the same day."""


def card_vs_market(conn: sqlite3.Connection, company_id: int, windows=(21, 63)) -> dict[str, Any]:
    """Card 5: "beat the Nifty 3 of 6" — one tally per forward window, over complete windows only, and
    the same for the sector, the average stock and the median one (`against`).

    `followed` is the latest release with a complete first window, whose figures the card shows, and
    `latest` the latest release of all. `app` counts the releases the app answered and `studies` those
    that are still the studies' own, which know no average stock.
    """
    rule = "complete windows only; a window that is not over yet is too recent and is not counted"
    rows = answers(conn, company_id, "vs_market", subject_like="release/%")

    def tally(window: int, market: str) -> Tally:
        found = [row["measures"].get(f"fwd{window}_x_{market}") for row in rows]
        complete = [m["value"] for m in found if m is not None and m["status"] == "ok" and m["value"] is not None]
        return Tally({"beat": sum(1 for value in complete if value > 0)}, len(complete), rule)

    def followed(row: dict[str, Any]) -> bool:
        stock = row["measures"].get(f"fwd{windows[0]}_ret")
        return stock is not None and stock["status"] == "ok"

    studies = _still_the_studies(conn, company_id, "vs_market", rows)
    return {
        "windows": {window: tally(window, "nb") for window in windows},
        "against": {window: {market: tally(window, market) for market in MARKETS} for window in windows},
        "latest": rows[-1] if rows else None,
        "followed": next((row for row in reversed(rows) if followed(row)), None),
        "app": len(rows) - studies,
        "studies": studies,
        # The releases with no window to count, each with which kind of gap it is and why.
        "gaps": [
            {key: row["result"][key] for key in ("subject", "subject_date", "status", "reason")}
            for row in rows if row["result"]["status"] != "ok"
        ],
        "run": latest_run(conn, company_id, "vs_market"),
        "meant_before": meant_before(conn, CARD_LINES["vs_market"]),
    }


def card_valuation(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """Card 6: the valuation of the latest release, with anything held back said plainly."""
    rows = answers(conn, company_id, "valuation", subject_like="release/%")
    latest = rows[-1] if rows else None
    with_pe = sum(
        1
        for row in rows
        if "pe" in row["measures"] and row["measures"]["pe"]["status"] == "ok"
    )
    studies = _still_the_studies(conn, company_id, "valuation", rows)
    return {
        "latest": latest,
        "releases": rows,
        "with_a_pe": with_pe,
        "of": len(rows),
        "app": len(rows) - studies,
        "studies": studies,
        "run": latest_run(conn, company_id, "valuation"),
        "meant_before": valuation_meant_before(conn, latest),
    }


def card_balance_sheet(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """Card 7: borrowings, cash and what the receivables are doing."""
    rows = answers(conn, company_id, "balance_sheet", subject_like="release/%")
    latest = rows[-1] if rows else None
    return {
        "latest": latest,
        "releases": rows,
        "run": latest_run(conn, company_id, "balance_sheet"),
        "meant_before": balance_sheet_meant_before(conn, latest),
    }


def card_risks_news(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """Card 8: the dated flags — news items, corporate actions and what the checks flagged.

    `risks` is the check's answer for the company now (pledges and NSE's surveillance file), when it
    has run; `flags` holds every answer, the releases' news windows included, oldest first.
    `newest_release` is the company's newest results release in the store, picked here at read time,
    so the card can tell whether the last window answered is that release's or an older one's."""
    news = conn.execute(
        "SELECT * FROM news_item WHERE company_id = ? ORDER BY published_at DESC", (company_id,)
    ).fetchall()
    actions = conn.execute(
        "SELECT * FROM corporate_action WHERE company_id = ? ORDER BY ex_date DESC", (company_id,)
    ).fetchall()
    flags = answers(conn, company_id, "risks_news")
    risks = next((a for a in flags if a["result"]["subject"] == "company"), None)
    windows = [a for a in flags if a["result"]["subject"].startswith("release/")]
    newest = conn.execute(
        "SELECT 'release/' || period_end || '/' || basis AS subject, period_end FROM filing"
        " WHERE company_id = ? AND kind = 'results' AND basis IS NOT NULL"
        " ORDER BY period_end DESC, basis DESC LIMIT 1",
        (company_id,),
    ).fetchone()
    latest = (
        windows[-1]
        if windows and newest is not None and windows[-1]["result"]["subject_date"] == newest["period_end"]
        else None
    )
    return {
        "news": news,
        "corporate_actions": actions,
        "flags": flags,
        "risks": risks,
        "newest_release": dict(newest) if newest is not None else None,
        "run": latest_run(conn, company_id, "risks_news"),
        "meant_before": risks_news_meant_before(conn, risks, latest),
    }


def risks_news_meant_before(
    conn: sqlite3.Connection, risks: dict[str, Any] | None, latest: dict[str, Any] | None
) -> dict[str, Any]:
    """The line for the card's finding, in the order the card picks its finding: a bad item before
    the latest results, a pledge in one of the study's bands (10% or more), a surveillance stage
    (which no study measured), a smaller pledge (which the studies did not measure either), nothing
    flagged before the latest results, and otherwise the plain fact that news is readable for one
    quarter only. `latest` is the newest results release's news window, None when that window is
    not answered: an older release's window has no line of its own here."""
    window_code = latest["result"]["code"] if latest and latest["result"]["status"] == "ok" else None
    if window_code == "flagged":
        return meant_before(conn, "news-bad-item")
    measures = risks["measures"] if risks else {}
    pledged = measures.get("encumbered_pct_of_promoter")
    pledged = pledged["value"] if pledged is not None and pledged["status"] == "ok" else None
    if pledged is not None and pledged >= 25:
        return meant_before(conn, "shp-pledge-heavy")
    if pledged is not None and pledged >= 10:
        return meant_before(conn, "shp-pledge-band")
    stages = measures.get("surveillance")
    if stages is not None and stages["status"] == "ok" and stages["text"] not in (None, "none"):
        return meant_before(
            conn, None,
            none_because="the studies did not measure what being on NSE's surveillance lists has meant",
        )
    if pledged:
        return meant_before(
            conn, None,
            none_because="the studies measured pledges from 10% of the promoters' holding, not below",
        )
    if window_code == "nothing flagged":
        return meant_before(conn, "news-bad-item")
    return meant_before(conn, CARD_LINES["risks_news"] if risks is None else "news-coverage")


def report(conn: sqlite3.Connection, company_id: int) -> dict[str, Any]:
    """All eight cards for one company, the way the report screen assembles them."""
    return {
        "company": conn.execute(
            "SELECT * FROM company WHERE company_id = ?", (company_id,)
        ).fetchone(),
        "results_quality": card_results_quality(conn, company_id),
        "price_reaction": card_price_reaction(conn, company_id),
        "shareholding": card_shareholding(conn, company_id),
        "breakouts": card_breakouts(conn, company_id),
        "vs_market": card_vs_market(conn, company_id),
        "valuation": card_valuation(conn, company_id),
        "balance_sheet": card_balance_sheet(conn, company_id),
        "risks_news": card_risks_news(conn, company_id),
    }


# --- what is held: the "pull the data" screen -----------------------------


def held(
    conn: sqlite3.Connection,
    company_id: int,
    *,
    instrument_key: str | None,
    price_locators: Sequence[str] = (),
    benchmarks: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """What the store really holds for one company, a kind of data at a time, counted here.

    `instrument_key` is the key its prices are asked for under (None without a current ISIN), and
    `price_locators` are the beginnings of the locators its price answers are recorded under:
    `source` has no company column, so that is how the last try, a failed one included, is found.
    `companies` beside a kind is how many companies the store holds any of it for, which tells "none
    for this one" from "hardly any for anyone".
    """
    return {
        "companies": conn.execute("SELECT count(*) FROM company").fetchone()[0],
        "results": _held_filings(conn, company_id, "results"),
        "shareholding": _held_filings(conn, company_id, "shareholding"),
        "corporate_actions": _held_rows(conn, company_id, "corporate_action", "ex_date"),
        "news": _held_rows(conn, company_id, "news_item", "published_at"),
        "prices": _held_prices(conn, company_id, instrument_key, price_locators),
        "benchmarks": {
            name: _current_series(conn, key) for name, key in (benchmarks or {}).items()
        },
    }


def _held_filings(conn: sqlite3.Connection, company_id: int, kind: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT count(*) AS count, min(f.period_end) AS first, max(f.period_end) AS last,"
        "       max(s.fetched_at) AS fetched_at,"
        "       ifnull(sum(s.outcome = 'absent'), 0) AS no_file"
        "  FROM filing f JOIN source s USING (source_id) WHERE f.company_id = ? AND f.kind = ?",
        (company_id, kind),
    ).fetchone()
    form = conn.execute(
        "SELECT xbrl_format FROM filing WHERE company_id = ? AND kind = ? AND xbrl_format IS NOT NULL"
        " ORDER BY period_end DESC, filing_id DESC LIMIT 1",
        (company_id, kind),
    ).fetchone()
    companies = conn.execute(
        "SELECT count(DISTINCT company_id) FROM filing WHERE kind = ?", (kind,)
    ).fetchone()[0]
    return dict(row, format=form and form["xbrl_format"], companies=companies)


def _held_rows(conn: sqlite3.Connection, company_id: int, table: str, when: str) -> dict[str, Any]:
    row = conn.execute(
        f"SELECT count(*) AS count, min(t.{when}) AS first, max(t.{when}) AS last,"
        f"       max(s.fetched_at) AS fetched_at"
        f"  FROM {table} t JOIN source s USING (source_id) WHERE t.company_id = ?",
        (company_id,),
    ).fetchone()
    companies = conn.execute(f"SELECT count(DISTINCT company_id) FROM {table}").fetchone()[0]
    return dict(row, companies=companies)


_SERIES = (
    "SELECT p.instrument_key, p.vendor, p.fetched_at, count(b.session_date) AS count,"
    "       min(b.session_date) AS first, max(b.session_date) AS last"
    "  FROM price_series p LEFT JOIN price_bar b USING (series_id)"
    " WHERE p.superseded_by IS NULL AND p.interval = 'day' AND "
)
_UPSTOX = "p.vendor = 'upstox' AND p.adjustment = 'vendor_adjusted'"


def _current_series(conn: sqlite3.Connection, key: str | None) -> dict[str, Any]:
    """The current Upstox series of one instrument; a count of 0 when there is none."""
    row = conn.execute(
        f"{_SERIES}{_UPSTOX} AND p.instrument_key = ? GROUP BY p.series_id"
        " ORDER BY p.series_id DESC LIMIT 1",
        (key,),
    ).fetchone()
    if row is None:
        return {"count": 0, "first": None, "last": None, "fetched_at": None}
    return {name: row[name] for name in ("count", "first", "last", "fetched_at")}


def _held_prices(
    conn: sqlite3.Connection, company_id: int, key: str | None, locators: Sequence[str]
) -> dict[str, Any]:
    tried = None
    if locators:
        where = " OR ".join("substr(locator, 1, ?) = ?" for _ in locators)
        tried = conn.execute(
            f"SELECT fetched_at, outcome, detail FROM source WHERE kind = 'upstox_day' AND ({where})"
            " ORDER BY fetched_at DESC, source_id DESC LIMIT 1",
            [arg for locator in locators for arg in (len(locator), locator)],
        ).fetchone()
    # Prices held that are not the series above: an earlier ISIN's, or NSE's own unadjusted ones.
    others = conn.execute(
        f"{_SERIES}p.instrument_key IN (SELECT 'NSE_EQ|' || value FROM company_alias"
        "   WHERE company_id = ? AND kind = 'isin')"
        f" AND NOT ({_UPSTOX} AND p.instrument_key = ifnull(?, ''))"
        " GROUP BY p.series_id ORDER BY p.vendor DESC, first",
        (company_id, key),
    ).fetchall()
    return dict(_current_series(conn, key), instrument_key=key, last_try=tried, others=others)


def _is_quarter_end(period_end: str) -> bool:
    return period_end[5:] in ("03-31", "06-30", "09-30", "12-31")


def _pct(row: sqlite3.Row, numerator: str, denominator: str) -> float | None:
    top, bottom = row[numerator], row[denominator]
    if top is None or not bottom:
        return None
    return 100.0 * top / bottom
