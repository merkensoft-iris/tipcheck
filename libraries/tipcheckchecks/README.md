# tipcheckchecks

TipCheck's checks as the app runs them for the company the user picks: the runner every check plugs
into, and the checks themselves. So far: **results quality** (card 1) and **against the market** (card 5).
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
| `benchmarks.py` | What a stock is measured against over the same days, for any check to import: the Nifty, its sector's index, the average and the median stock |
| `checks/results_quality.py` | Card 1, live: fetch, step 1, step 5, one answer per release since 2018 |
| `checks/vs_market.py` | Card 5, live from the prices held: one answer per release since 2018 |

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

`benchmarks.py` computes no answer and knows nothing of releases beyond the day one is bought, so the
reaction check can use it as it is.

```sh
python -m pytest libraries/tipcheckchecks
```

The tests load the committed seed pack and hand the fetch a stand-in for nsefilings' client that
serves `libraries/tipcheckxbrl/tests/fixtures` and records every URL asked, each of which must be
under the public archive; a test that opens a connection fails.
