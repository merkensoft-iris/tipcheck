# tipcheckchecks

TipCheck's checks as the app runs them for the company the user picks: the runner every check plugs
into, and the checks themselves. So far: **results quality** (card 1), **how price took past results**
(card 2), **shareholding and pledges** (card 3), **breakouts and base** (card 4), **against the market**
(card 5), **the valuation** (card 6), **the balance sheet** (card 7) and **risks and news** (card 8).
The app's sidecar starts a run and relays its progress (`sidecar/README.md`); this package writes
every answer and run through `tipcheckstore.save_run`, the only writer (`docs/store.md`).

```python
from tipcheckchecks import registered, run_checks
from tipcheckxbrl.fetch import load_nsefilings

progress = run_checks(conn, company_id, "data", nse=load_nsefilings("<trader-essence>/libraries/nsefilings/src"))
progress.snapshot()   # {"running": False, "steps": [{"check_id": "results_quality", "state": "partial", "said": ...}, ...]}
```

| Module | What it is |
|---|---|
| `runner.py` | Finds the checks, runs them in card order, and keeps the one-`check_run`-per-check rule and the progress the screen reads |
| `benchmarks.py` | What a stock is measured against over the same days, for any check to import: the Nifty, its sector's index, the average and the median stock |
| `releases.py` | What the checks that follow the price after a release share: which releases, what stops them, and the studies' answers they must not write over with a gap |
| `xbrlfetch.py` | The results XBRL fetch results quality, the valuation and the balance sheet read from, made once in a run whichever asks first |
| `checks/results_quality.py` | Card 1, live: fetch, step 1, step 5, one answer per release since 2018 |
| `checks/price_reaction.py` | Card 2, live from the prices held: one answer per release since 2018 |
| `checks/shareholding.py` | Card 3, live: fetch, read each shareholding file, step 6, one answer per quarter end since 2018 |
| `checks/breakouts.py` | Card 4, live from the day prices held: one answer per breakout since 2018, and one for where the stock stands |
| `checks/vs_market.py` | Card 5, live from the prices held: one answer per release since 2018 |
| `checks/valuation.py` | Card 6, live: the same fetch, step 5's valuation on the day prices held and the shareholding filing's count, one answer per release since 2018 |
| `checks/balance_sheet.py` | Card 7, live: the same fetch, step 5's balance sheet, one answer per release since 2018 |
| `checks/risks_news.py` | Card 8, live: step 6's pledges and NSE's surveillance file for the company now, and each release's news window since 2018 |
| `nsearchive.py` | NSE's public archive files that are not XBRL, fetched through nsefilings' client: the surveillance file, the list of equities and the announcements feed |
| `surveillance.py`, `announcements.py` | Reading those files for one company; the announcements read by results-reaction-18-v4's own rules |

## The runner

A check is a module in `checks/` that defines `CHECK`, an object with `check_id`, `version`, `title`,
`card_order`, `params` (JSON text) and `run(ctx) -> Finished`. The runner finds every such module by
itself, so a later check is one new module and nothing else changes.

For every check, whatever it does, the runner:

- puts its version in `check_def` before it runs;
- writes **one `check_run`**. A check that saved its own run hands back what `save_run` did; one that
  could not run, or that raised, gets a `cant_run` or `failed` run here, with the reason in words and
  no answer. What a check that raised left uncommitted is rolled back first, so it is not written
  with its run. A `done` run that found nothing new writes no row, only moves `last_checked_at`
  (`save.py` rule 6);
- stops asking NSE once a check meets NSE's refusal, whether it hands it back (`Finished.nse_refused`)
  or records it on its context (`ctx.nse_refused`) and then raises: every later check in the run gets
  no nsefilings, and `nse_missing` says why;
- updates `Progress` as the check starts, says what it is doing (`ctx.say`) and ends, under a lock,
  so another thread can read `snapshot()`.

`Context` gives a check the store, the company, the data folder, the clock, and nsefilings when it is
set up (`nse`; else `nse_missing` says why), and `shared`, one dict for every check in the run, so a
later check can reuse what an earlier one did (the results XBRL fetch). There is no overall result: the runner keeps each
check's own status and words, and nothing adds them up.

## Results quality

Labelled `origin = app`, version `1.0.0`, no study. For the company:

1. **Fetch** the results XBRL files the store lists and the data folder lacks, from 2017 on, with
   `tipcheckxbrl.fetch` (through `xbrlfetch`, so a run fetches them once for both checks): **NSE's public archive only, never its `/api/`**, through nsefilings' client,
   so GET only, one request every 1.5 s or more host-wide, only the archive's XBRL directory, not
   during 08:00-16:30 IST on a weekday, and **stopped at NSE's first refusal**. 2017 is fetched
   because a 2018 quarter is read against the same quarter a year earlier and the quarter six months
   earlier. Without nsefilings nothing is asked, and what is already in the data folder is read.
2. **Step 1**, results direction, with `tipcheckrecompute.direction.compute_company` over the profit,
   revenue and EPS the store holds for each of the company's filings (the seed loaded them from the
   harvest's `financials.csv`, so this is step 1's own input), and the length the store settled for
   each. A half-year brings its year-to-date figures, so the method names it for what it is; a filing
   whose length is not settled is left out, as step 5 leaves it.
3. **Step 5**, the signs underneath, with `tipcheckxbrl.run.recompute_company(..., checks=("results_quality",),
   label=<the app's>, since="2018-01-01")`: one answer per release since 2018 holding both steps.

A release step 1 cannot judge is written with why and no direction (a half-year: `not_in_filing`, "this
filing gives only half-year figures"; no earlier quarter: `unavailable`), and step 5 reads no sign
against a headline it does not have. A release whose file, or an earlier filing it reads, is not here
yet is not written, so its answer stays as it was, and the run is `partial` with each reason and its
count. A company with no results filing since 2018 in the store gets a `cant_run` run saying so.

Step 1 from the store agrees with the studies' direction on every NAZARA, PVRINOX and HONASA release
(`tests/test_results_quality.py`); where it differs elsewhere it is for the reasons
`libraries/tipcheckrecompute/README.md` lists.

**What it does not do.** It fetches only files the store already lists: finding a company's filings on
NSE (its listing API) is not part of this version, so a filing after the seed's harvest, or a company
the harvest did not cover, has nothing to fetch, and the run says so. Prices are not read: this card
takes none.

## Against the market

Labelled `origin = app`, version `1.0.0`. It reads prices already on this computer and fetches nothing.

**Each results release since 2018 is one answer.** The stock is bought at the close of the first session
it traded on once the release was out (before 15:30 IST, that day's; otherwise the next), and held for 5,
10, 21, 42 and 63 sessions. Over the very same days stand:

| Measure | What it is |
|---|---|
| `fwd<w>_ret` | the stock |
| `fwd<w>_nb`, `_x_nb` | the Nifty, as NIFTYBEES (the Nifty 50 fund), the studies' stand-in for it; and the stock less it |
| `fwd<w>_sec`, `_x_sec` | NSE's index of the company's sector (`upstoxday.SECTOR_INDICES`); `sector_index` names it |
| `fwd<w>_avg`, `_x_avg` | the average NSE stock bought the same day, by `libraries/tipcheckmarket`'s rule |
| `fwd<w>_med`, `_x_med` | the median stock: half did better, half worse |
| `fwd<w>_avg_stocks`, `_avg_unexplained`, `_avg_under_1` | how many were averaged, and left out for a price jump NSE's lists do not explain or for a price under 1 rupee |

`fwd_bought` and `fwd<w>_end` are the two days. Sessions are counted over every day any of the held prices
knows. NIFTYBEES keeps its dividends and the other three leave them out, as the stock's own prices do.

**What is not there says so:**

| | |
|---|---|
| A window not over | `too_recent`, with how many sessions are in |
| No `market.sqlite` in the data folder, or one that ends too early | the average and the median are `unavailable`, and why. The Nifty and the sector stand |
| The store has no sector for the company; its sector has no index; the index has no prices here | `unavailable`; `not_applicable`; `not_computed` |
| The stock has no price on the last day | its last price, as in the average. If its prices held end before that day there is no number: a stock that stopped trading and an old pull look the same from here |
| It did not trade in the 5 sessions after the release | `unavailable` |
| The prices start after the release | `before_price_history` |

The run is `partial` when the market file or the sector index's prices are missing, or when a release keeps
a study's answer because these prices cannot follow it. With no prices for the company or for the Nifty, or
a split or bonus gone ex since the pull, it is `cant_run` and the stored answers stay.

**The studies' answers** are superseded by version and kept in the history. Where these prices cannot
follow a release a study measured, the study's answer stays and the run says how many: a number is never
written over with a gap. Two things differ from theirs: their sector was the plain average of the sector's
stocks, not an index, and they also stored whether the price got back to where it was (`fwd<w>_back`) and
the ten sessions before, which this check does not.

`benchmarks.py` computes no answer and knows nothing of releases beyond the day one is bought, which is
why the reaction check below reads the same one.

## How price took past results

Labelled `origin = app`, version `1.0.0`. It reads prices already on this computer and fetches nothing.
The rule and its thresholds are the studies' own.

**Each results release since 2018 is one answer.** Its move is the close of the **reaction session** against
the last close before the release:

| Released, IST | Reaction session |
|---|---|
| before 15:30 on a session's day, before the open included | that day's |
| at 15:30 or after, on a weekend or on a holiday | the next |
| and that one is a short special session | the one after it, the two read as one |

The short ones are listed by date in `SHORT_SESSIONS`: the nine Muhurat sessions of 2018 to 2026, and NSE's two
disaster-recovery drills of 2024. The studies met two Muhurat sessions and folded both; the rest are the
same kind of day, each under a quarter of a usual day's turnover. A full session on a weekend counts as any other.
**The next Muhurat date has to be added there** once NSE announces it.

| Move | The result went up | The result went down |
|---|---|---|
| up 2% or more | `followed` | `opposed` |
| under 2% either way | `ignored` | `ignored` |
| down 2% or more | `opposed` | `followed` |

Up, flat or down is the store's **results-quality answer** for the release, so that check runs first, and its
answer is one of this one's inputs. A flat result, one that check could not judge, or one it has no answer
for, gets no such word: the move is kept, with why it is not judged.

| Measure | What it is |
|---|---|
| `reaction_return`, `last_close_before`, `first_session`, `reaction_session` | the move, and the days it is over |
| `market_move`, `excess_vs_market` | the Nifty, as NIFTYBEES, over the same days; and the stock less it |
| `sector_index_move`, `excess_vs_sector_index` | NSE's index of the company's sector; `reaction_sector_index` names it |
| `average_move`, `median_move`, `excess_vs_average`, `excess_vs_median` | the average and the median NSE stock over the same session |
| `average_stocks`, `average_unexplained`, `average_under_1` | how many were averaged, and left out |
| `market_vs_results`, `sector_vs_results` | whether each moved with the results, by 0.5% and 1% or more |
| `gap` | the first session's open against the last close before |
| `reaction_2session`, `reaction_5session` | from the last close before the release's day; and five sessions from the reaction session on |
| `runup10`, `runup20`, `runup60` | into the last close before the release |

**What is not there says so**, in the same words as against the market, and:

| | |
|---|---|
| The reaction runs over a folded session, or the stock's last close is older than one session | the average and the median are `not_computed`: they are worked out for one session. The Nifty and the sector stand |
| A `market.sqlite` made before the one-session average | the average and the median are `unavailable` until the folder is loaded again, and the run is `partial` |
| The five sessions are not all in, or the one after a short session is not | `too_recent` |

**The studies' answers** are superseded by version and kept in the history. One stays where these prices cannot
follow the release, or where the store no longer has a direction for a release the study judged. What the
studies also stored stays with them: India VIX, the market's breadth and its gate, which these prices
cannot give, and a few this check does not work out again (the distance from the year's high, the market's
month and the sector's week before). Their `sector_move` is the plain average of the sector's stocks; the index
has names of its own so the two are never taken for each other.

**A demerger is not a split.** NSE lists no ratio for one. If the vendor's prices leave it in, a demerger that
goes ex on a reaction session reads as a fall.

## Breakouts and base

Labelled `origin = app`, version `1.0.0`. It reads the company's current Upstox series from the store
and fetches nothing: new prices come from "Pull the data", which needs the Upstox sign-in.

The rule is the one both breakout studies used, so the evidence pack's lines describe what it finds:

| | |
|---|---|
| Base | the **longest** run of 15 to 60 sessions, ending the session before, whose highest high is at most 12% above its lowest low and whose closes drift at most 4% of their mean (least-squares slope times length less one). It may not start before the last breakout |
| Breakout | a close above the base's top, the close before at or under it; median traded value over the 50 sessions before (30 at least) of Rs 10 crore or more |
| Held | no close at or under the old top in the 20 sessions after. Until all 20 are in it is `open`, never not held, even when it has already fallen back. A 5% rise is its own fact |

**Answers.** `breakout/<date>` for each since 2018: `held`, `not_held`, `open`, or `series_ended` when
the prices break off first. And `company`, where it stands at the last stored close:

| `company` | When |
|---|---|
| `holding` | its latest breakout is under 20 sessions old, with no close back at or under the top |
| `in_base` | a base ends at the last close |
| `fell_back` | its latest breakout is under 20 sessions old and fell back, with no new base yet |
| `none` | none of these |
| no code, `before_price_history` | under 30 sessions of unbroken prices |
| no code, `not_applicable` | it trades under Rs 10 crore a session: the studies' finding does not cover it |

With no prices, or a split or bonus gone ex since they were pulled, the run is `cant_run` and the
stored answers stay. A session not yet final is never read.

**Where it differs from the studies**, because Upstox's bars do:

- They carry no traded value, so close times volume stands in for it.
- They are already adjusted for splits, so nothing is adjusted here. An opening 25% down or 60% up on
  the close before starts a new series, where the studies took some of those for a split.
- The studies started a new series after any missed session. A day bar does not say which days were
  sessions, so here it takes more than a week without one.

**The studies' answers.** One for a day this check also finds is superseded by version and kept in the
history; the 2026 scan had called a breakout held only if it also rose 5%, and the long study stored
unfinished ones as not held. The rest stay and are counted apart on the card. A breakout of this
check's own that prices pulled again no longer show becomes `not_applicable`, with why.

**Not computed here:** the return against the sector (`from_breakout_*_x_sec`), and against the Nifty
(`_x_nb`, from the stored NIFTYBEES series) while the store holds none.

## The balance sheet

Labelled `origin = app`, version `1.0.0`, no study. For the company:

1. **Fetch** the same files as results quality, through `xbrlfetch`. The first check in a run that
   asks fetches them; a later ask fetches nothing and says how many are still missing and why
   ("this run asked NSE for them once already, and does not ask twice", or that the earlier fetch
   stopped with an error, naming it), so after results quality this
   check asks NSE for nothing. 2017 is fetched because a 2018 balance sheet is read against the one a
   year before. On its own, it fetches them the same way, under the same terms.
2. **Step 5**, the balance sheet, with `tipcheckxbrl.run.recompute_company(..., checks=("balance_sheet",),
   label=<the app's>, since="2018-01-01")` and `tipcheckxbrl.method.balance_sheet` unchanged: each
   release since 2018 read off the latest March or September filing on its basis and that filing a
   year earlier — borrowings over equity and its change, goodwill over assets, operating cash flow
   over profit, free cash flow and the receivables gap. One answer per release.

A release whose own file, or whose balance-sheet filing, is not here yet is not written, so its answer
stays as it was, and the run is `partial` with each reason and its count; a held-back balance-sheet
filing is named the same way. A figure that needs the year-earlier balance sheet when that one is not
fetched yet is `unavailable` with why, not 0. A bank's, an NBFC's or an insurer's balance sheet is
not read this way (Phase 1 screen 19, state c): each release is written with every measure
`not_applicable` and why, and the run says so. A company with no results filing since 2018 in the
store gets a `cant_run` run saying so.

The card's "what this has meant before" is the evidence pack's line for its finding, borrowings over
equity (`bs-de`, with its `n`), and says why none applies where that is not known for the latest
release (`tipcheckstore.read.balance_sheet_meant_before`).

On NAZARA's Jul-Sep 2025 release it reads the same borrowings over equity, its change, free cash
flow, goodwill share and operating cash flow over profit as the study did
(`tests/test_balance_sheet.py`); where step 5 differs from the study elsewhere it is for the reasons
`libraries/tipcheckxbrl/README.md` lists. Prices are not read.

## The valuation

Labelled `origin = app`, version `1.0.0`, no study. For the company:

1. **Prices.** The close each release is struck on comes from the day prices already in the store,
   through `tipcheckxbrl.prices.StorePrices` (the company's `NSE_EQ|<ISIN>` series, across every ISIN
   it has had). New prices come from "Pull the data", which needs the Upstox sign-in; this check asks
   Upstox for nothing. With no prices held for the company it is `cant_run` ("No day prices are held
   for this company. Sign in to Upstox, pull its prices, and run this again."), it fetches nothing,
   and the stored answers stay.
2. **Fetch** the same files as results quality, through `xbrlfetch`: after results quality in a run it
   asks NSE for nothing. A 2018 release's trailing twelve months reach back into 2017.
3. **Step 5**, the valuation, with `tipcheckxbrl.run.recompute_company(..., checks=("valuation",),
   prices=..., label=<the app's>, since="2018-01-01")` and `tipcheckxbrl.method.valuation` unchanged:
   each release since 2018 priced on the last close before its calendar day, on the share count of
   the company's own shareholding filing (`tipcheckxbrl.shares`, `share_count_from_shp/1`, the rows
   shareholding keeps, carried across any split or bonus up to the date Upstox's close is adjusted
   to), over the four quarters to it and its balance-sheet filing: market value, P/E, P/E against
   its own earlier P/Es of the same basis, P/B and EV/EBITDA. One answer per release.

A release is not written, so its answer stays as it was, and the run is `partial` with each reason and
its count (Phase 1 screen 19), when:

| | |
|---|---|
| It came out before the first close held (state j) | "released before the day prices held begin (<day>), so there is no close before it" |
| It came out after the prices were last pulled | "released after the day prices held were pulled (to <day>), so the close before it is not in: pull the prices again". `StorePrices` alone would take the last close held, however old |
| Its share count fails its check (state f) | the count carried to the date the close is adjusted to and that date's own filing are more than 1.5 times apart: a split or bonus is missing from the store, so no valuation rather than one off by it |
| No shareholding filing reports a count by the price date | said so |
| A quarter it reads, or its balance-sheet filing, is not here yet | the file and why, as for the balance sheet |

A bank's or an insurer's P/B, and a lender's or an insurer's EV/EBITDA, are `not_applicable` with why
(state c); a loss over the year gives a P/E that is `not_applicable`. A company with no results filing
since 2018 in the store gets a `cant_run` run saying so.

**NAZARA's Jul-Sep 2025.** Phase 1 found the study's valuation about four times too low: it priced the
close after the 4:1 bonus-and-split on an EPS-implied 79.9M shares and read a P/E of 29.0. Here it is
struck on the shareholding filing's 370,465,024 shares and reads 134.4, the P/E the seed corrected the
study's to (`tests/test_valuation.py`).

The card's "what this has meant before" is the evidence pack's line for its finding, the trailing P/E
(`val-pe`, with its `n`), and says why none applies where the latest release has no P/E: the study
bucketed positive P/Es only (`tipcheckstore.read.valuation_meant_before`).

## Shareholding and pledges

Labelled `origin = app`, version `1.0.0`, no study. For the company:

1. **Fetch** every shareholding XBRL file the store lists and the data folder lacks, from October
   2017 on, with `tipcheckxbrl.fetch.wanted_shareholding` and `fetch`: the same archive directory,
   client, pacing, quiet hours and stop at NSE's first refusal as results quality, **never NSE's
   `/api/`**. The seed kept each file's name, not its URL, so the URL is the archive's XBRL directory
   and the name, as the harvest listed it. The filings between quarter ends are fetched too: they
   carry the share count. The quarter before 2018 is fetched because the first 2018 quarter is
   compared with it. A refusal stops the fetch even when its `refused` row cannot be written (a store
   locked by another writer), so no later check in the run asks NSE.
2. **Read** each file on this computer with `tipcheckrecompute.shp`, v5's parse (the one behind every
   `shareholding` row the seed loaded). A filing the seed could only record as not read, because the
   study had no file for it (53 filings) or could not parse it (1), gets its row filled from the file;
   a row the seed read is never changed, and where its file reads otherwise the run says which and
   how, and the store's row stands.
3. **Step 6**, the v5 pledge method, with `tipcheckrecompute.pledges.company_answers(...,
   since="2018-01-01", file_of=...)`: promoters' holding and its change, and the encumbered share of
   the promoters' holding and of all shares and its change, one answer per quarter-end filing since
   2018, each naming the file it was read from (and the one it is compared with).

A quarter whose file is not on this computer (not fetched yet, the fetch failed or was refused, or
NSE's archive answered 404) or could not be read is not written, and the run is `partial` with each
reason and its count; a filing with no XBRL file at all is left out under step 6's own category. A
quarter end the store lists no filing for is counted too, from the company's first since 2018 to the
latest the store holds for any company, so a gap is not read as a company with fewer quarters
(ABBOTINDIA's store lists only its four 2018 quarters: 4 of 35 read, not "4 of 4"). With
nothing answered the run is `cant_run`, and so is a company with no shareholding filing since 2018 in
the store, or none for a quarter's end.

**The share count.** A valuation is struck on the shareholding filing's count (`docs/store.md`,
`share_count_from_shp/1`), which `tipcheckxbrl.shares` reads from each filing's `shareholding` row:
its `as_of` and `total_shares`. This check keeps that count: every filing since 2018, quarter end or
not, is read from its file, the rows the studies could not read are filled, and a count that differs
from its file is named in the run. The valuation reads it there; nothing is copied into this
check's answers.

**What this has meant before.** The card picks its line by the latest quarter's pledge
(`read.shareholding_meant_before`): a quarter or more of the promoters' holding pledged,
`shp-pledge-heavy` (n 118); 10-25%, `shp-pledge-band` (n 119); otherwise the promoters' holding's own
line, `shp-promoter-no-signal` (n 3,152).

**What it does not do.** As for results quality, it reads only the filings the store lists: a
shareholding filing after the seed's harvest has nothing to fetch, and the run cannot say it exists.
## Risks and news

Labelled `origin = app`, version `1.0.0`, no study. Two kinds of answer:

**The risks now**, subject `company`:

- **Pledges**: step 6, the v5 pledge method (`tipcheckrecompute.pledges`), over the shareholding
  filings the store holds — pledged, non-disposal undertaking and other encumbrance together, as a
  share of the promoters' holding and of all shares, for the latest quarter-end filing it answers.
- **Surveillance**: NSE's surveillance file, `REG1_IND<DDMMYY>.csv`, the newest one published (the
  evening of a session, for the next one): whether the company is at a GSM, long- or short-term ASM,
  ESM or insolvency stage, and NSE's other indicators on it (a default, encumbrance over 50%, loss
  making and so on), said beside the stages and not counted as a flag. A file already here is not
  asked for again. A company row with a cell read here cut short or not a whole number is read as
  nothing, with the reason, never as "no stage".

The answer is `flagged` when the company is at a surveillance stage or its promoters have pledged any
of their shares.

**News**, one answer per results release since 2018 (subject `release/<period_end>/<basis>`), over the
window results-reaction-18-v4 read: the 10 sessions before the release through the release day. The
sessions are NSE's own, from the first of the Nifty 50, NIFTYBEES and the company whose day bars held
reach back past the window to the release day; when none does, weekdays stand in for them (an exchange holiday in the
window then leaves it one session short), and the answer's `window_basis` says which. What an
announcement is about, and what counts as a bad item, are the study's own rules, unchanged, so a
`flagged` window is what the evidence pack's line counted.

- A window that starts **before 22 Sep 2026** has no news archive (Phase 1 call 6 (a)): written
  `unavailable`, with the date. Back-filling it from NSE's announcements archive is the next piece.
- A later one is read from the announcements the store holds: the studies' import, and the company's
  items from **NSE's announcements feed** (`Online_announcements.xml`), fetched at every run and kept
  as `news_item` rows. The feed holds NSE's latest announcements only, so each copy covers from its
  oldest item to when NSE built it (its `lastBuildDate`, or when it was fetched if that is earlier),
  and the copies held cover only the stretches where one reaches back to the last. A copy with an
  item whose time cannot be read covers nothing. A window with a bad item is `flagged` whatever else it holds; one with none is
  `nothing flagged` only when the copies held cover the whole of it and its sessions were counted from
  day bars held: a weekday count can end a holiday short, with a bad item just outside it. A window
  that is neither is not written, so its answer (the study's, for the Sep-2026 quarter) stays as it
  was, and the run is `partial` with the count and why (not covered, or no day prices).
- An item names its company, not its symbol: it is matched by the symbol at the front of its
  attachment's file name, or by its name against NSE's list of equities (`EQUITY_L.csv`, fetched
  once a day) for the company's current symbols and ISINs. Without that list no stretch is taken as
  covered.

**What it does not read.** Block and bulk deals and Upstox headlines, the study's other two sources
(`deal_coverage` says so); NSE's announcements before the feed copies held, which only its `/api/`
lists and which is not asked. The three files are fetched as the results XBRL is: **NSE's public
archive only**, through nsefilings' client, its host-wide pacing, its quiet hours and its stop at the
first refusal, with nsefilings' run lock held. A refusal stops the fetch even when its `refused` row
cannot be written (a store locked by another writer): it is kept on the context (`Context.nse_refused`)
the moment it comes, so no later check in the run asks NSE.

The card's "what this has meant before" line is picked by what the check found
(`tipcheckstore.read.risks_news_meant_before`): a bad item before the latest results, a pledge in the
study's 25%-and-over or 10-25% band, a surveillance stage (which no study measured, and the card says
so), a pledge below 10% (which the studies did not measure either), the latest window read, or else that only one quarter's news could be read. "The latest" is the
window of the company's newest results release in the store; an older release's window, when the
newest one's is not written, has no line of its own.

```sh
python -m pytest libraries/tipcheckchecks
```

The tests load the committed seed pack and hand the fetch a stand-in for nsefilings' client that
serves `libraries/tipcheckxbrl/tests/fixtures`, `libraries/tipcheckrecompute/tests/fixtures` and
`tests/fixtures/nse` and records every URL asked, each of which must be under the public archive; a
test that opens a connection fails.
