# tipcheckchecks

TipCheck's checks as the app runs them for the company the user picks: the runner every check plugs
into, and the checks themselves: **results quality** (card 1) and **risks and news** (card 8).
The app's sidecar starts a run and relays its progress (`sidecar/README.md`); this package writes
every answer and run through `tipcheckstore.save_run`, the only writer (`docs/store.md`).

```python
from tipcheckchecks import registered, run_checks
from tipcheckxbrl.fetch import load_nsefilings

progress = run_checks(conn, company_id, "data", nse=load_nsefilings("<trader-essence>/libraries/nsefilings/src"))
progress.snapshot()   # {"running": False, "steps": [{"check_id": "results_quality", "state": "partial", "said": ...}]}
```

| Module | What it is |
|---|---|
| `runner.py` | Finds the checks, runs them in card order, and keeps the one-`check_run`-per-check rule and the progress the screen reads |
| `checks/results_quality.py` | Card 1, live: fetch, step 1, step 5, one answer per release since 2018 |
| `checks/risks_news.py` | Card 8, live: step 6's pledges and NSE's surveillance file for the company now, and each release's news window since 2018 |
| `nsearchive.py` | NSE's public archive files that are not XBRL, fetched through nsefilings' client: the surveillance file, the list of equities and the announcements feed |
| `surveillance.py`, `announcements.py` | Reading those files for one company; the announcements read by results-reaction-18-v4's own rules |

## The runner

A check is a module in `checks/` that defines `CHECK`, an object with `check_id`, `version`, `title`,
`card_order`, `params` (JSON text) and `run(ctx) -> Finished`. The runner finds every such module by
itself, so a later check (T14-T20) is one new module and nothing else changes.

For every check, whatever it does, the runner:

- puts its version in `check_def` before it runs;
- writes **one `check_run`**. A check that saved its own run hands back what `save_run` did; one that
  could not run, or that raised, gets a `cant_run` or `failed` run here, with the reason in words and
  no answer. What a check that raised left uncommitted is rolled back first, so it is not written
  with its run. A `done` run that found nothing new writes no row, only moves `last_checked_at`
  (`save.py` rule 6);
- stops asking NSE once a check hands back NSE's refusal (`Finished.nse_refused`): every later check
  in the run gets no nsefilings, and `nse_missing` says why;
- updates `Progress` as the check starts, says what it is doing (`ctx.say`) and ends, under a lock,
  so another thread can read `snapshot()`.

`Context` gives a check the store, the company, the data folder, the clock, and nsefilings when it is
set up (`nse`; else `nse_missing` says why). There is no overall result: the runner keeps each
check's own status and words, and nothing adds them up.

## Results quality

Labelled `origin = app`, version `1.0.0`, no study. For the company:

1. **Fetch** the results XBRL files the store lists and the data folder lacks, from 2017 on, with
   `tipcheckxbrl.fetch`: **NSE's public archive only, never its `/api/`**, through nsefilings' client,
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
first refusal, with nsefilings' run lock held.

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
serves `libraries/tipcheckxbrl/tests/fixtures` and `tests/fixtures/nse` and records every URL asked,
each of which must be under the public archive; a test that opens a connection fails.
