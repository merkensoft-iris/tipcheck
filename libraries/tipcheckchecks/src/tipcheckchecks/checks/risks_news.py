"""Card 8, risks and news, live for the company the user picks.

**Risks now**, one answer, subject `company`:

- **Pledges**: step 6, the v5 pledge method (`tipcheckrecompute.pledges`), over the shareholding
  filings the store holds; the latest quarter-end filing it answers is the one read.
- **Surveillance**: NSE's surveillance file (`REG1_IND`), the latest one published, fetched from
  NSE's public archive (`..nsearchive`): whether the company is at a GSM, ASM, ESM or insolvency
  stage, and NSE's other indicators on it.

It is `flagged` when the company is at a surveillance stage or its promoters have pledged any of
their shares.

**News**, one answer per results release since 2018, subject `release/<period_end>/<basis>`: the
study's window (results-reaction-18-v4: the 10 sessions before the release through the release day,
counted from the first series of day bars held that reaches it, or weekdays when none does,
`window_basis` saying which),
read by the study's rules for a bad item (`..announcements`). A release whose window starts before
22 Sep 2026 has no news archive (Phase 1 call 6 (a)), and says so. A later one is read from the
announcements the store holds: the studies' import, and the items of NSE's announcements feed that
this computer has fetched. The feed holds only NSE's latest announcements, so a window is `nothing
flagged` only when the copies held cover the whole of it and its sessions were counted from day
bars held (a weekday count can end a holiday short, with a bad item just outside it); a bad item is
`flagged` whatever the rest of the window holds. A window neither is not written, so its answer stays
as it was, and the run is `partial` with the count and why.

Nothing here asks NSE's `/api/`: the three files are under the public archive, through nsefilings'
client, its pacing, its quiet hours and its stop at the first refusal.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from tipcheckrecompute import pledges
from tipcheckstore.save import Answer, Measure, RunSpec, save_run

from .. import announcements, nsearchive, surveillance
from ..announcements import IST
from ..runner import ORIGIN, Context, Finished

CHECK_ID = "risks_news"
VERSION = "1.0.0"
"""The app's own version: step 6's pledges, NSE's surveillance file, and the study's news window and
rules over the announcements held."""
SINCE = "2018-01-01"
NEWS_FROM = "2026-09-22"
WINDOW_SESSIONS = 10
PUBLISHED_BY = time(17, 0)  # a surveillance file is out by this time the evening it is named for
LOOK_BACK = 5  # weekdays of surveillance files asked for, newest first

PARAMS = json.dumps(
    {
        "since": SINCE,
        "pledges": {"method": pledges.VERSION},
        "surveillance": {"file": "REG1_IND", "stages": sorted(surveillance.STAGES.values())},
        "news": {
            "from": NEWS_FROM,
            "window": f"{WINDOW_SESSIONS} NSE sessions before the release session through the release day",
            "sessions": "the day bars held for the Nifty 50, NIFTYBEES or the company; else weekdays, said so",
            "rules": "results-reaction-18-v4 scripts/news.py, v4tab.py BAD",
            "sources": ["the studies' import", "NSE's announcements feed, as fetched"],
        },
    },
    sort_keys=True,
    separators=(",", ":"),
)

NEW_MEASURES = (
    ("surveillance", "NSE surveillance stages", "text", CHECK_ID,
     "Each GSM, long- and short-term ASM, ESM and insolvency stage NSE's surveillance file lists the company at"),
    ("surveillance_other", "NSE's other indicators", "text", CHECK_ID,
     "Default, pledge, encumbrance over 50%, loss making and the other indicators NSE's surveillance file sets"),
    ("surveillance_as_of", "Surveillance file of", "date", CHECK_ID,
     "The session the surveillance file is named for; it carries the next session's state"),
    ("pledge_as_of", "Shareholding filing of", "date", CHECK_ID, "The quarter end of the shareholding filing read"),
    ("window_basis", "Sessions counted from", "text", CHECK_ID,
     "The day bars the news window's sessions were counted from, or that weekdays stood in for them"),
)
SESSION_SERIES = ("NSE_INDEX|Nifty 50", "NSE_EQ|INF204KB14I2")
"""The market's own sessions, the Nifty 50 and NIFTYBEES, by their Upstox instrument keys
(`upstoxday.BENCHMARKS`), when the store holds their day bars. The app does not pull them yet; the
company's own day bars come after them, and a day it was suspended is not in those."""
UNCOVERED = "uncovered"
NO_SESSIONS = "no sessions"
"""Why a release's news window is not written: the announcements held do not cover it, or it is
clear but its sessions could only be counted as weekdays."""
DEALS_NOT_READ = "block and bulk deals are not read by this version"


class RisksNews:
    check_id = CHECK_ID
    version = VERSION
    title = "Risks and news"
    card_order = 8
    params = PARAMS

    def run(self, ctx: Context) -> Finished:
        conn, started = ctx.conn, ctx.now()
        symbols, isins = _current(conn, ctx.company_id, "nse_symbol"), _current(conn, ctx.company_id, "isin")
        releases = _releases(conn, ctx.company_id)
        if not symbols and not releases:
            return Finished(
                "cant_run",
                "This company has no current NSE symbol and no results filing since 2018 in this store, "
                "so there is nothing to look up.",
                "no current NSE symbol and no results filing since 2018 listed for this company",
            )
        def refused(why: str) -> None:
            ctx.nse_refused = why  # kept even if this check raises after it

        with nsearchive.session(conn, ctx.data_dir, ctx.nse, cli=ctx.nse_cli, nse_missing=ctx.nse_missing,
                                now=ctx.now, clock=ctx.clock, on_refused=refused) as fetch:
            ctx.say("Reading NSE's surveillance file")
            watch = _surveillance(ctx, fetch, symbols)
            ctx.say("Reading NSE's announcements feed")
            news = _announcements(ctx, fetch, symbols, isins)

        ctx.say("Reading the pledges and each release's news window")
        pledge = _pledge(conn, ctx.company_id)
        sessions = _sessions(conn, isins)
        answers = [_risks_answer(ctx.company_id, pledge, watch)]
        read, early, untimed, uncovered, uncounted = 0, 0, 0, 0, 0
        for release in releases:
            answer = _release_answer(conn, ctx.company_id, release, news, sessions)
            if answer == UNCOVERED:
                uncovered += 1
                continue
            if answer == NO_SESSIONS:
                uncounted += 1
                continue
            answers.append(answer)
            if answer.status == "ok":
                read += 1
            elif release.released_at:
                early += 1
            else:
                untimed += 1

        reasons = []
        if fetch.refused:
            reasons.append(f"NSE refused a request ({fetch.refused}), so nothing more was asked and what this "
                           "computer holds was read")
        elif fetch.not_asked:
            reasons.append(f"NSE's archive was not asked ({fetch.not_asked}), so what this computer holds was read")
        reasons += [why for why in (watch.problem, news.problem) if why]
        if uncovered:
            reasons.append(f"not written: {_n(uncovered, 'release')} since 22 Sep 2026 whose news window the "
                           "announcements held do not cover")
        if uncounted:
            reasons.append(f"not written: {_n(uncounted, 'release')} since 22 Sep 2026 with nothing flagged but no "
                           "day prices held for its window, so its sessions could not be counted")
        status, reason = ("partial" if reasons else "done"), "; ".join(reasons) or None
        _ensure_measures(conn)
        outcome = save_run(conn, RunSpec(
            company_id=ctx.company_id, check_id=CHECK_ID, version=VERSION, origin=ORIGIN, started_at=started,
            status=status, reason=reason, data_as_of=watch.day, finished_at=ctx.now(), params=PARAMS,
        ), answers)
        news_said = f"News: {read} of {_n(len(releases), 'release')} since 2018 read; {early} with no news archive (before 22 Sep 2026)"
        if untimed:
            news_said += f", {untimed} with no release time in the store"
        if uncovered:
            news_said += f", {uncovered} not covered by the announcements held"
        if uncounted:
            news_said += f", {uncounted} with no day prices to count the window's sessions"
        said = [pledge.said, watch.said, news_said + "."]
        if news.said:
            said.append(news.said)
        if outcome.run_id is None:
            said.append("Nothing new since the last run.")
        return Finished(status, " ".join(said), reason, outcome, nse_refused=fetch.refused)


# --- the releases -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Release:
    subject: str
    period_end: str
    filing_id: int
    released_at: str | None


def _releases(conn: sqlite3.Connection, company_id: int) -> list[Release]:
    """One per results period and basis since 2018: the newest filing, released when the first was."""
    out: dict[tuple[str, str], Release] = {}
    for f in conn.execute(
        "SELECT filing_id, period_end, basis, broadcast_at FROM filing"
        " WHERE company_id = ? AND kind = 'results' AND basis IS NOT NULL AND period_end >= ?"
        " ORDER BY period_end, basis, ifnull(broadcast_at, ''), filing_id",
        (company_id, SINCE),
    ):
        key = (f["period_end"], f["basis"])
        first = out.get(key)
        released = first.released_at if first and first.released_at else f["broadcast_at"]
        out[key] = Release(f"release/{f['period_end']}/{f['basis']}", f["period_end"], f["filing_id"], released)
    return list(out.values())


@dataclass(frozen=True)
class Sessions:
    """NSE's sessions, as the day bars of one series held in the store record them."""

    series_id: int
    instrument_key: str
    days: tuple[date, ...]


def _sessions(conn: sqlite3.Connection, isins: list[str]) -> list[Sessions]:
    """The sessions of each series held of the Nifty, NIFTYBEES and the company, in that order, newest
    pull first."""
    held = []
    for key in (*SESSION_SERIES, *(f"NSE_EQ|{isin}" for isin in isins)):
        row = conn.execute(
            "SELECT series_id FROM price_series WHERE instrument_key = ? AND interval = 'day'"
            " AND superseded_by IS NULL ORDER BY ifnull(last_date, '') DESC, series_id DESC LIMIT 1",
            (key,),
        ).fetchone()
        if row is None:
            continue
        days = tuple(date.fromisoformat(r[0]) for r in conn.execute(
            "SELECT session_date FROM price_bar WHERE series_id = ? ORDER BY session_date", (row[0],)))
        if days:
            held.append(Sessions(row[0], key, days))
    return held


def window(released_at: str, held: Sequence[Sessions] = ()) -> tuple[date, date, Sessions | None]:
    """The study's window: from the 10th session before the release session to the release day, and
    the sessions it was counted from. Those are NSE's own, from the first series held whose day bars
    reach from before the window to the release day; when none does, weekdays stand in for them, and
    the window is one session short for each exchange holiday in it."""
    day = datetime.fromisoformat(released_at).astimezone(IST).date()
    for sessions in held:
        at = next((i for i, d in enumerate(sessions.days) if d >= day), None)
        if at is not None and at >= WINDOW_SESSIONS:
            return sessions.days[at - WINDOW_SESSIONS], day, sessions
    session = day
    while session.weekday() >= 5:
        session += timedelta(days=1)
    start, back = session, 0
    while back < WINDOW_SESSIONS:
        start -= timedelta(days=1)
        if start.weekday() < 5:
            back += 1
    return start, day, None


def _release_answer(conn: sqlite3.Connection, company_id: int, release: Release, news: "News",
                    sessions: Sequence[Sessions] = ()) -> Answer | str:
    """The release's news window answered, or why it is not written (`UNCOVERED`, `NO_SESSIONS`)."""
    base = dict(company_id=company_id, check_id=CHECK_ID, subject=release.subject,
                subject_date=release.period_end)
    inputs: list[tuple[str, int]] = [("filing", release.filing_id)]
    if not release.released_at:
        return Answer(**base, status="unavailable", inputs=inputs,
                      reason="the release time is not in the store, so its news window cannot be placed")
    start, end, basis = window(release.released_at, sessions)
    if basis is not None:
        inputs.append(("series", basis.series_id))
    if start.isoformat() < NEWS_FROM:
        return Answer(**base, status="unavailable", inputs=inputs,
                      reason=f"no news archive before 22 Sep 2026: this release's window starts {start.isoformat()}")
    items = conn.execute(
        "SELECT source_id, categories FROM news_item WHERE company_id = ?"
        " AND substr(published_at, 1, 10) BETWEEN ? AND ? ORDER BY published_at, news_id",
        (company_id, start.isoformat(), end.isoformat()),
    ).fetchall()
    categories: set[str] = set()
    counted = 0
    for item in items:
        cats = json.loads(item["categories"] or "[]")
        if cats:
            counted += 1
            categories.update(cats)
            inputs.append(("source", item["source_id"]))
    opens = datetime.combine(start, time(0, 0), IST)
    closes = datetime.combine(end, time(23, 59, 59), IST)
    full = announcements.covered(news.spans, opens, closes)
    flagged = bool(categories & announcements.BAD)
    if not flagged and not full:
        return UNCOVERED
    if not flagged and basis is None:
        return NO_SESSIONS  # a weekday window can end a holiday short: clear is not known
    inputs += [("source", c.source_id) for c in news.copies
               if c.covers_from and datetime.fromisoformat(c.covers_from) <= closes
               and datetime.fromisoformat(c.covers_to) >= opens]
    measures = [
        Measure("window_from", text=start.isoformat()),
        Measure("window_to", text=end.isoformat()),
        Measure("window_basis", text=f"NSE sessions, from the day bars held for {basis.instrument_key}"
                if basis is not None else "weekdays: no day bars held reach this window, so an exchange "
                "holiday in it leaves it one session short"),
        Measure("news_items", value=float(counted)),
        Measure("coverage", text="full" if full else "partial"),
        Measure("deal_coverage", status="not_computed", reason=DEALS_NOT_READ),
    ]
    if categories:
        measures.append(Measure("categories", text="; ".join(sorted(categories))))
    return Answer(**base, code="flagged" if flagged else "nothing flagged", measures=measures,
                  inputs=sorted(set(inputs)))


# --- pledges ----------------------------------------------------------------------------------


class Pledge:
    def __init__(self, measures: list[Measure], inputs: list[tuple[str, int]], flagged: bool | None, said: str):
        self.measures, self.inputs, self.flagged, self.said = measures, inputs, flagged, said


def _pledge(conn: sqlite3.Connection, company_id: int) -> Pledge:
    """Step 6's answer for the latest quarter-end shareholding filing it can answer."""
    found = pledges.company_answers(conn, company_id)  # step 6 itself, unchanged; nothing is saved here
    if not found or not found[0]:
        why = "no quarter-end shareholding filing with an encumbrance section in the store"
        return Pledge([Measure(n, status="unavailable", reason=why) for n in
                       ("encumbered_pct_of_promoter", "encumbered_pct_of_all", "encumbered_change", "pledge_as_of")],
                      [], None, f"Pledges: not known ({why}).")
    latest = found[0][-1]
    wanted = {m.name: m for m in latest.measures}
    measures = [wanted["encumbered_pct_of_promoter"], wanted["encumbered_pct_of_all"], wanted["encumbered_change"],
                Measure("pledge_as_of", text=latest.subject_date)]
    share = wanted["encumbered_pct_of_promoter"]
    when = _day(latest.subject_date)
    if share.status != "ok" or share.value is None:
        return Pledge(measures, list(latest.inputs), None, f"Pledges: not known for {when} ({share.reason}).")
    said = (f"Pledged: {share.value:.1f}% of the promoters' shares ({when} filing)." if share.value > 0
            else f"No promoter shares pledged ({when} filing).")
    return Pledge(measures, list(latest.inputs), share.value > 0, said)


# --- surveillance -----------------------------------------------------------------------------


class Watch:
    def __init__(self):
        self.measures: list[Measure] = []
        self.inputs: list[tuple[str, int]] = []
        self.flagged: bool | None = None
        self.day: str | None = None
        self.said = ""
        self.problem: str | None = None


def _reg1_locator(day: date) -> str:
    return f"raw/nse/reg1-ind/REG1_IND{day:%d%m%y}.csv"


def _surveillance(ctx: Context, fetch: nsearchive.Session, symbols: list[str]) -> Watch:
    """The newest surveillance file, held or fetched, read for the company's current symbols."""
    watch = Watch()
    now = ctx.clock().astimezone(IST)
    day = now.date() if now.time() >= PUBLISHED_BY else now.date() - timedelta(days=1)
    tried: list[str] = []
    found: tuple[date, int] | None = None
    while len(tried) < LOOK_BACK and symbols:
        if day.weekday() < 5:
            locator = _reg1_locator(day)
            held = nsearchive.held_source(ctx.conn, ctx.data_dir, nsearchive.REG1_KIND, locator)
            if held is not None:
                found = (day, held)
                break
            got = fetch.get(nsearchive.Want(nsearchive.REG1_KIND, nsearchive.REG1_URL.format(day), locator,
                                            surveillance.looks_right))
            if got.outcome == "not_asked":
                break
            tried.append(f"{day.isoformat()}: {got.outcome}")
            if got.outcome == "content":
                found = (day, got.source_id)
                break
            if got.outcome != "absent":
                if got.outcome == "failed":  # a refusal, or nothing asked, is the run's own reason
                    watch.problem = f"surveillance file not fetched: {got.detail}"
                break
        day -= timedelta(days=1)
    if found is None and symbols:
        found = _newest_reg1(ctx)
        if found is None and watch.problem is None and tried:
            watch.problem = "no surveillance file found: " + "; ".join(tried)
    if not symbols:
        why = "the company has no current NSE symbol"
        watch.measures = [Measure(n, status="unavailable", reason=why)
                          for n in ("surveillance", "surveillance_other", "surveillance_as_of")]
        watch.said = f"Surveillance: not known ({why})."
        return watch
    if found is None:
        stopped = fetch.refused or fetch.not_asked
        why = watch.problem or (f"none on this computer, and none fetched: {stopped}" if stopped
                                else "no surveillance file on this computer")
        watch.measures = [Measure(n, status="unavailable", reason=why)
                          for n in ("surveillance", "surveillance_other", "surveillance_as_of")]
        watch.said = f"Surveillance: not known ({why})."
        return watch
    day, source_id = found
    watch.day, watch.inputs = day.isoformat(), [("source", source_id)]
    reading = surveillance.read((ctx.data_dir / _reg1_locator(day)).read_bytes(), symbols)
    as_of = Measure("surveillance_as_of", text=day.isoformat())
    if isinstance(reading, str):
        why = f"the surveillance file of {day.isoformat()} could not be read: {reading}"
        watch.measures = [Measure("surveillance", status="not_measured", reason=why),
                          Measure("surveillance_other", status="not_measured", reason=why), as_of]
        watch.said = f"Surveillance: not known ({why})."
    elif reading is None:
        why = f"{', '.join(symbols)} is not listed in NSE's surveillance file of {day.isoformat()}"
        watch.measures = [Measure("surveillance", status="not_in_filing", reason=why),
                          Measure("surveillance_other", status="not_in_filing", reason=why), as_of]
        watch.said = f"Surveillance: {why}."
    else:
        watch.flagged = bool(reading.stages)
        watch.measures = [Measure("surveillance", text=reading.stage_words),
                          Measure("surveillance_other", text=reading.indicator_words), as_of]
        watch.said = (f"Surveillance: {reading.stage_words} in NSE's file of {_day(day.isoformat())}."
                      if reading.stages else f"Surveillance: no stage in NSE's file of {_day(day.isoformat())}.")
    return watch


def _newest_reg1(ctx: Context) -> tuple[date, int] | None:
    """The newest surveillance file this computer holds, when the latest could not be had."""
    folder = ctx.data_dir / "raw/nse/reg1-ind"
    days = []
    for path in folder.glob("REG1_IND*.csv") if folder.is_dir() else ():
        try:
            days.append(datetime.strptime(path.stem[len("REG1_IND"):], "%d%m%y").date())
        except ValueError:
            continue
    for day in sorted(days, reverse=True):
        held = nsearchive.held_source(ctx.conn, ctx.data_dir, nsearchive.REG1_KIND, _reg1_locator(day))
        if held is not None:
            return day, held
    return None


def _risks_answer(company_id: int, pledge: Pledge, watch: Watch) -> Answer:
    measures = [*pledge.measures, *watch.measures]
    inputs = sorted(set(pledge.inputs + watch.inputs))
    base = dict(company_id=company_id, check_id=CHECK_ID, subject="company", measures=measures, inputs=inputs)
    if pledge.flagged is None and watch.flagged is None:
        return Answer(**base, status="unavailable", reason="neither the pledges nor NSE's surveillance file could be read")
    if pledge.flagged or watch.flagged:
        return Answer(**base, code="flagged")
    if pledge.flagged is None or watch.flagged is None:  # one is clear, the other not known: no finding
        return Answer(**base)
    return Answer(**base, code="nothing flagged")


# --- announcements ----------------------------------------------------------------------------


class News:
    def __init__(self):
        self.copies: list[announcements.Copy] = []
        self.spans: list[tuple[str, str]] = []
        self.said = ""
        self.problem: str | None = None


def _announcements(ctx: Context, fetch: nsearchive.Session, symbols: list[str], isins: list[str]) -> News:
    """Fetch the feed and NSE's list of equities, then keep every item of the company's that the
    copies held carry as a `news_item`, and say what stretches of time they cover."""
    conn, news = ctx.conn, News()
    today = ctx.clock().astimezone(IST).date().isoformat()
    equity = f"raw/nse/equity-list/EQUITY_L.{today}.csv"
    if nsearchive.held_source(conn, ctx.data_dir, nsearchive.EQUITY_KIND, equity) is None:
        got = fetch.get(nsearchive.Want(nsearchive.EQUITY_KIND, nsearchive.EQUITY_URL, equity,
                                        announcements.equity_looks_right))
        if got.outcome in ("failed", "absent"):
            news.problem = f"NSE's list of equities not fetched: {got.detail}"
    stamp = ctx.now().replace("-", "").replace(":", "")[:15]
    got = fetch.get(nsearchive.Want(nsearchive.ANNOUNCEMENTS_KIND, nsearchive.ANNOUNCEMENTS_URL,
                                    f"raw/nse/announcements/Online_announcements.{stamp}.xml",
                                    announcements.looks_right))
    if got.outcome in ("failed", "absent"):
        why = f"announcements feed not fetched: {got.detail}"
        news.problem = f"{news.problem}; {why}" if news.problem else why

    names: set[str] = set()
    newest = _newest(conn, ctx.data_dir, nsearchive.EQUITY_KIND)
    if newest is not None:
        found = announcements.company_names((ctx.data_dir / newest["locator"]).read_bytes(), symbols, isins)
        names = found if isinstance(found, set) else set()
    mine = {s.upper() for s in symbols}
    added = 0
    for source in conn.execute(
        "SELECT source_id, locator, fetched_at FROM source WHERE kind = ? AND outcome = 'content'"
        " ORDER BY fetched_at, source_id",
        (nsearchive.ANNOUNCEMENTS_KIND,),
    ).fetchall():
        path = ctx.data_dir / source["locator"]
        if not path.is_file():
            continue
        feed = announcements.parse_feed(path.read_bytes())
        if isinstance(feed, str):
            continue
        news.copies.append(announcements.Copy(source["source_id"], source["fetched_at"], feed.items,
                                              feed.built, feed.unplaced))
        for item in feed.items:
            if announcements.is_company(item, mine, names):
                added += _keep(conn, ctx.company_id, item, source["source_id"])
    conn.commit()
    if names:  # without the company's name an item filed under it alone is missed, so nothing is covered
        news.spans = announcements.coverage(news.copies)
    elif news.copies:
        why = "the company's name is not known from NSE's list of equities, so the feed's items are matched by symbol only"
        news.problem = f"{news.problem}; {why}" if news.problem else why
    if news.copies:
        first = min(c.fetched_at for c in news.copies)
        news.said = (f"NSE's announcements feed: {_n(len(news.copies), 'copy', 'copies')} held since {_day(first[:10])}, "
                     f"{_n(added, 'new item')} for this company.")
    return news


def _keep(conn: sqlite3.Connection, company_id: int, item: announcements.Item, source_id: int) -> int:
    """One item of the company's as a `news_item`, once: 1 when it was new."""
    if conn.execute(
        "SELECT 1 FROM news_item WHERE company_id = ? AND published_at = ? AND ifnull(url, '') = ?",
        (company_id, item.published_at, item.url),
    ).fetchone():
        return 0
    words = item.text.split("|SUBJECT:")[0].strip()
    conn.execute(
        "INSERT INTO news_item (company_id, published_at, subject, title, url, categories, source_id)"
        " VALUES (?,?,?,?,?,?,?)",
        (company_id, item.published_at, item.subject or None, words or item.company, item.url or None,
         json.dumps(announcements.categorize(item.subject, item.company, item.text), separators=(",", ":")),
         source_id),
    )
    return 1


# --- shared -----------------------------------------------------------------------------------


def _current(conn: sqlite3.Connection, company_id: int, kind: str) -> list[str]:
    """The company's current aliases of one kind: an old symbol may be another company's now."""
    return [r["value"] for r in conn.execute(
        "SELECT value FROM company_alias WHERE company_id = ? AND kind = ? AND valid_to IS NULL"
        " ORDER BY ifnull(valid_from, '') DESC, value",
        (company_id, kind),
    )]


def _newest(conn: sqlite3.Connection, data_dir: Path, kind: str) -> sqlite3.Row | None:
    for row in conn.execute(
        "SELECT locator FROM source WHERE kind = ? AND outcome = 'content' ORDER BY fetched_at DESC, source_id DESC",
        (kind,),
    ):
        if (data_dir / row["locator"]).is_file():
            return row
    return None


def _n(count: int, word: str, words: str | None = None) -> str:
    return f"{count} {word if count == 1 else words or word + 's'}"


def _day(iso: str | None) -> str:
    if not iso:
        return "an unknown date"
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {d:%b %Y}"


def _ensure_measures(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO measure_def (name, label, unit, check_id, description) VALUES (?,?,?,?,?)",
            NEW_MEASURES,
        )


CHECK = RisksNews()
