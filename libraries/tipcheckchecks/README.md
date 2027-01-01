# tipcheckchecks

TipCheck's checks as the app runs them for the company the user picks: the runner every check plugs
into, and the checks themselves. So far: **results quality** (card 1) and **breakouts and
base** (card 4).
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
| `checks/breakouts.py` | Card 4, live from the day prices held: one answer per breakout since 2018, and one for where the stock stands |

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
(`_x_nb`, from the stored NIFTYBEES series) while the store holds none, as the app does not pull it.

```sh
python -m pytest libraries/tipcheckchecks
```

The tests load the committed seed pack and hand the fetch a stand-in for nsefilings' client that
serves `libraries/tipcheckxbrl/tests/fixtures` and records every URL asked, each of which must be
under the public archive; a test that opens a connection fails.
