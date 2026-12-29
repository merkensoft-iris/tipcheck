# tipcheckxbrl

Step 5 of the recompute of the 550's releases (design report §2.10): the quality of each quarter,
its balance sheet, its share count and its valuation, read from the results XBRL files themselves
with v4's method (`xq.py`, `bs.py`, `bsval.py`), the share count taken from the company's own
shareholding filing. Answers are saved through `tipcheckstore`'s `save.py`, labelled
`origin = recomputed`, study `recompute:v3v4`, version `recompute-v3v4/1`, one `check_run` per check.

```sh
# what would be fetched, asking NSE nothing
bin/tipcheck-xbrl fetch --db data/tipcheck.sqlite --data-dir data \
    --nsefilings <trader-essence>/libraries/nsefilings/src --symbol NAZARA --dry-run
# fetch it (outside 08:00-15:45 IST on a weekday; nsefilings' pacing; stops on NSE's first refusal)
bin/tipcheck-xbrl fetch --db data/tipcheck.sqlite --data-dir data --nsefilings ... --symbol NAZARA
# recompute from what is in the data folder
bin/tipcheck-xbrl run --db data/tipcheck.sqlite --data-dir data --symbol NAZARA
# the acceptance check against the study's own answers
bin/tipcheck-xbrl compare --db data/tipcheck.sqlite --events <recovered>/.../events.csv --differences diff.csv
```

`--all` in place of `--symbol` means every company: for `fetch` that is the full 13,734-file fetch,
which waits for the captain's word.

| Module | What it is |
|---|---|
| `fetch.py` | Asks NSE, through `nsefilings`, for the files the store lists and the data folder lacks. Every answer is a `source` row |
| `instance.py` | One XBRL instance: the quarter, the year to date, the balance sheet, the words |
| `method.py` | The v4 method as pure functions, its thresholds and every rule in its docstring |
| `shares.py` | `share_count_from_shp/1`: the shareholding filing's count, carried across splits and bonuses |
| `prices.py` | The interface the price layer fills (`close_before`), and `NoPrices` until it does |
| `run.py` | One company: gathers each release's filings, applies the method, saves through `save.py` |
| `compare.py` | The recomputed answers against `events.csv`, measure by measure |

## Fetching: nsefilings, from another repository

The files are fetched by trader-essence's `libraries/nsefilings` — the one tool the captain allowed
NSE's `/api/` for — given on the command line (`--nsefilings`), not copied here. Its client keeps
every term of that exception: GET only, one request per 1.5 s host-wide, only files under
`https://nsearchives.nseindia.in/corporate/xbrl/`, no request during 08:00-15:45 IST on a weekday,
and the first refusal (401/403/429, or a block page where XBRL was expected) stops the run with no
retry. This package holds nsefilings' host-wide run lock while it fetches.

The store already knows every file: the seed loaded the harvest's `manifest.csv` as one `source` row
per filing, locator `raw/nse/results-xbrl/<SYMBOL>/<file>.xml`, detail the URL. A fetched file lands
at that locator under the data folder and gets a new `source` row with its sha256; a 404 is an
`absent` row (not asked again), a transient failure a `failed` row (asked again next time), a
refusal a `refused` row and the end of the run.

## Prices: how the price layer plugs in

The valuation is struck on the last close before the release (the last session strictly before
the release's calendar date, as v4 did). The price layer is a slice of its own, so `run` takes any
object with `close_before(company_id, day) -> Price | None`; `Price` carries the session date, the
close and the `price_series` id, which becomes an input of the answer (so a full re-pull after a
split re-prices it and keeps the old answer in the trail). Until then `NoPrices` answers None for
every release: **no valuation is written**, the study's answer stays current, and the run's report
says why. `prices.StorePrices` reads the store's own `price_bar` for the company's current Upstox
series, ready for when the bars arrive.

## Step 1 and the one `results_quality` answer

The store keeps one current answer per subject, and step 1's headline (direction, change, size …)
and step 5's signs are both `results_quality`. The signs also depend on step 1's direction (a sign
"reads against" the headline). So `run` writes `results_quality` only when it is handed step 1 —
an object with `params` and `part(conn, company_id, period_end, basis) -> Step1Part` — and then
writes one answer holding both: step 1's measures and code, step 5's signs, and both steps' inputs.
Without it, `results_quality` is reported as waiting on step 1 and nothing is written for it.

## How close the recompute comes to v4

The study's scripts did not survive; its numbers did. Every rule in `method.py` was read back off
them and then checked, through this package's own `run` and `compare`, over the harvest's XBRL
files for all 3,662 releases in `events.csv` (offline; step 1's direction taken from `events.csv`,
and the close set so that the market value is the study's, so the ratios test everything but the
share count):

| Measure | Agree | Only v4 | Only recomputed | Differ |
|---|---|---|---|---|
| margin change, other income, exceptional items, tax, core profit, finance cost | 2,752–3,554 each | 0 | 2–7 | 0 |
| borrowings over six months | 1,213 | 0 | 87 | 0 |
| signs against the headline (the list) | 3,656 | — | — | 6 |
| D/E, its change, goodwill, OCF/profit, FCF, receivables gap | 1,127–3,649 each | 1–6 | 0–91 | 0–2 |
| P/E, P/B, EV/EBITDA (on v4's market value) | 2,559–3,286 each | 1–5 | 0–117 | 0–2 |

The differences, by name:

- **"Non-Consolidated" against "Standalone".** NSE's older listing labels a standalone filing
  "Non-Consolidated", the integrated one "Standalone". v4's balance-sheet and valuation code matched
  the label, so where the year-earlier filing (or a trailing quarter) came from the older listing it
  found none; the recompute reads both as standalone. That is most of the "only recomputed" counts:
  91 of D/E's change, 117 P/Es, 68 EV/EBITDAs.
- **Borrowings over six months:** 87 releases where both balance sheets are on file and v4 left
  the change blank; 48 of them are releases v4 did not judge. No rule in v4's other numbers
  explains the rest; the recompute reads them.
- **Balance sheets not in the harvest:** for 5 releases v4 read a March or September balance sheet
  whose filing is not in `manifest.csv`; the recompute says `not_in_filing`.
- **The sign count:** v4 wrote "2+" as 2; the recompute counts them all. On a flat or unjudged
  headline v4 wrote 0 signs; the recompute writes `not_applicable`, because nothing can read against
  a headline that has no direction.
- **A bank's credit quality:** v4 recorded none for any bank, and its bank rule cannot be read
  back; the recompute writes `not_computed`. An NBFC's (credit cost up a point or more of revenue)
  reproduces v4's 25 of 25.
- **P/E against its own history** follows the P/Es: where the recompute has a P/E v4 lacked, the
  history differs.
- **The share count** is the deliberate one: every valuation is struck on the shareholding filing's
  count, not on v4's paid-up-over-face-value or EPS-implied count.

```sh
python -m pytest libraries/tipcheckxbrl
```

The tests run with the network off (a test that opens a connection fails) against seven fixture
filings in `tests/fixtures/` — what they are and why each is there is in its `README.md`.
