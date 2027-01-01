# tipcheckchecks

TipCheck's checks as the app runs them for the company the user picks: the runner every check plugs
into, and the checks themselves. The first, and so far the only, is **results quality** (card 1).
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
   during 08:00-16:30 IST on a weekday, and **stopped at NSE's first refusal**. 2017 is fetched because a 2018 quarter is read against the same quarter a
   year earlier and the quarter six months earlier. Without nsefilings nothing is asked, and what is
   already in the data folder is read.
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

```sh
python -m pytest libraries/tipcheckchecks
```

The tests load the committed seed pack and hand the fetch a stand-in for nsefilings' client that
serves `libraries/tipcheckxbrl/tests/fixtures` and records every URL asked, each of which must be
under the public archive; a test that opens a connection fails.
