# tipcheckxbrl

Step 5 of the recompute of the 550's releases (design report §2.10): the quality of each quarter,
its balance sheet, its share count and its valuation, read from the results XBRL files themselves
with v4's method (`xq.py`, `bs.py`, `bsval.py`), the share count taken from the company's own
shareholding filing. Answers are saved through `tipcheckstore`'s `save.py`, labelled
`origin = recomputed`, study `recompute:v3v4`, version `recompute-v3v4/2` (`balance_sheet`:
`recompute-v3v4/3`; `results_quality`: step 1's version), one `check_run` per check.

```sh
# what would be fetched, asking NSE nothing
bin/tipcheck-xbrl fetch --db data/tipcheck.sqlite --data-dir data \
    --nsefilings <trader-essence>/libraries/nsefilings/src --symbol NAZARA --dry-run
# fetch it (outside 08:00-16:30 IST on a weekday; nsefilings' pacing; stops on NSE's first refusal)
bin/tipcheck-xbrl fetch --db data/tipcheck.sqlite --data-dir data --nsefilings ... --symbol NAZARA
# recompute from what is in the data folder
bin/tipcheck-xbrl run --db data/tipcheck.sqlite --data-dir data --symbol NAZARA [--step1 stored]
# the acceptance check against the study's own answers
bin/tipcheck-xbrl compare --db data/tipcheck.sqlite --events <recovered>/.../events.csv --differences diff.csv
```

`--all` in place of `--symbol` means every company: for `fetch` that is the full 13,734-file fetch,
which waits for the captain's word. Both `fetch` and `run --all` are heavy jobs: they neither start
nor carry on during 08:00-16:30 IST on a weekday (`run --all` checks before each company, and the
companies already done keep their saved runs).

| Module | What it is |
|---|---|
| `fetch.py` | Asks NSE, through `nsefilings`, for the files the store lists and the data folder lacks (results, and shareholding for the app). Every answer is a `source` row |
| `instance.py` | One XBRL instance: the quarter, the year to date, the balance sheet, the words |
| `method.py` | The v4 method as pure functions, its thresholds and every rule in its docstring |
| `shares.py` | `share_count_from_shp/1`: the shareholding filing's count, carried across splits and bonuses |
| `prices.py` | The interface the price layer fills (`close_before`), and `NoPrices` until it does |
| `run.py` | One company: gathers each release's filings, applies the method, saves through `save.py` |
| `compare.py` | The recomputed answers against `events.csv`, measure by measure |

## Fetching: nsefilings, from another repository

The files are fetched from **NSE's public archive only**, through the client of trader-essence's
`libraries/nsefilings`, given on the command line (`--nsefilings`), not copied here. NSE's `/api/` is
never asked: the captain allowed it for nsefilings' own quarterly run alone, so nsefilings'
`harvest.download`, which tries the download API first, is not used. The client keeps every term of
its pacing: GET only, one request per 1.5 s host-wide, only files under
`https://nsearchives.nseindia.in/corporate/xbrl/`, no request during 08:00-16:30 IST on a weekday
(nsefilings stops at 15:45; this host is quiet to 16:30), and the first refusal (401/403/429, or a
200 answer that is not XBRL: a block page) stops the run with no retry. A file is written through a
`.part` file. This package holds nsefilings' host-wide run lock while it fetches.

The store already knows every file: the seed loaded the harvest's `manifest.csv` as one `source` row
per filing, locator `raw/nse/results-xbrl/<SYMBOL>/<file>.xml`, detail the URL. A fetched file lands
at that locator under the data folder and gets a new `source` row with its sha256; a 404 is an
`absent` row (not asked again), a transient failure a `failed` row (asked again next time), a
refusal a `refused` row and the end of the run.

`wanted_shareholding` finds a company's shareholding XBRL files the same way, for the app's card 3
(`libraries/tipcheckchecks`): `raw/nse/shp-xbrl/<SYMBOL>/<file>.xml`, `source` kind `nse_shp_xbrl`.
The seed kept their names but not their URLs, so each is asked for at the archive's XBRL directory
and its name, as the harvest's `shareholding.csv` listed it; `fetch` takes them as it takes the
results files.

## Which period a filing covers

The store decides, not the file's dates alone: `run` hands `instance` the filing's settled length
(`filing.period_months`; `docs/store.md`, `period_length_from_filing/1`). There is no list here.

| In the store | How the filing is read |
|---|---|
| 3 months, and the file's main period is longer | its main-period figures are the quarter's, and never the year to date (35 filings) |
| 6 or 12 months | no quarter figures; the year to date as filed |
| no length, figures `held_back` | not read: the release is unanswerable, and wherever another release needs it the measure says `held_back` with the reason (3 filings) |
| no length, no figures | nothing was read at import, so the file's own dates decide |

Where file and store disagree in any other way, the file's reading stands and the run lists the
release (`file and store disagree`). A release that cannot be answered because of a held-back filing
is not written, except where an earlier recompute's `balance_sheet` or `valuation` answer is the
current one: that one is replaced by the reason, with no figures (`results_quality` is step 1's to
replace, by the same rule). Version 1 went by the dates alone, so the version is 2.

`balance_sheet` is version 3: version 2 took capex off operating cash flow with the sign it was
filed with, so a filing that tags its purchases of fixed and intangible assets as negative got a
free cash flow raised by them instead of lowered. Each purchase now counts as money spent, whatever
its sign, as v4's `bsval.py` took the size of capex. The valuation reads no free cash flow and stays
at version 2.

## Prices: how the price layer plugs in

The valuation is struck on the last close before the release (the last session strictly before
the release's calendar date, as v4 did). The price layer is a slice of its own, so `run` takes any
object with `close_before(company_id, day) -> Price | None`. `Price` carries the session date, the
close, the `price_series` id (an input of the answer, so a full re-pull after a split re-prices it
and keeps the old answer in the trail) and `adjusted_to`: the date through which the vendor has
adjusted the close for splits and bonuses. Upstox adjusts its whole history at every pull, so its
close for NAZARA's 13 Feb 2025 is the traded close divided by 4; the share count is then carried
across the same actions to the same date (`shares.py`), and checked against the shareholding filing
as of that date, so a split missing from `corporate_action` gives no valuation rather than one off
by the split.

Until the bars are in the store, `NoPrices` answers None for every release: **no valuation is
written**, the study's answer stays current, and the run's report says why. `prices.StorePrices` is
the object to hand the run once they are: it reads `price_bar` from the company's
`NSE_EQ|<ISIN>` series (the key the price layer stores), taking the last session before the day
across every ISIN the company has had (the newest series on a tie), and sets `adjusted_to` from a
vendor-adjusted series' `fetched_at`. `bin/tipcheck-xbrl run` reads closes this way by default
(`--prices none` for `NoPrices`); it asks no vendor for anything, and with no bars in the store it
prices nothing.

A valuation whose trailing quarters or balance-sheet filing are not fetched yet (or failed, or are
unreadable) is not written either, and the report gives the reason. A filing NSE never listed, one
its archive answered 404 for, or one held back, does not stop it; the measures that needed that
filing say why they are missing.

## Step 1 and the one `results_quality` answer

The store keeps one current answer per subject, and step 1's headline (direction, change, size …)
and step 5's signs are both `results_quality`. The signs also depend on step 1's direction (a sign
"reads against" the headline). So `run` writes `results_quality` only when it is handed step 1 —
an object with `params` and `part(conn, company_id, period_end, basis) -> Step1Part` — and then
writes one answer holding both: step 1's measures and code, step 5's signs, and both steps' inputs.
Without it, `results_quality` is reported as waiting on step 1 and nothing is written for it.

The app runs the same method for the company the user picks (`libraries/tipcheckchecks`):
`recompute_company(..., checks=("results_quality",), label=Label(origin="app", ...), since="2018-01-01")`
writes that check alone, labelled as the app's, for the releases from 2018, still reading the earlier
filings a 2018 release is compared with.

`run.StoredStep1` (`bin/tipcheck-xbrl run --step1 stored`) is that object when step 1 has already
saved its own answers: it reads each release's current `results_quality` answer of step 1's version,
less step 5's measures, and this run overwrites it in place with both. Step 1 runs first; a
release step 1 did not answer is not written here either, nor is one whose year-earlier or
six-months-earlier filing is not fetched yet (or failed, or is unreadable): step 1's answer stays
current until a later fetch brings the file in. A filing NSE never listed, one its archive answered
404 for, or one held back, is a permanent gap; that release is written, and each measure that needed
the filing says so. Re-running step 1 on its own afterwards would drop the signs again, so the two
run in that order.

## How close the recompute comes to v4

The study's scripts did not survive; its numbers did. Every rule in `method.py` was read back off
them and then checked, through this package's own `run` and `compare`, over the harvest's XBRL
files for all 3,662 releases in `events.csv` (offline; step 1's direction taken from `events.csv`,
and the close set so that the market value is the study's, so the ratios test everything but the
share count). That count was made before the settled lengths were used: the 35 quarters above count
there as having no figures, as in v4, and the 3 held-back filings as read by their dates. It has not
been made again, nor since free cash flow took capex whatever its sign (`balance_sheet` version 3).

| Check | Measure | Agree | Differ | Only v4 | Only recomputed | Neither |
|---|---|---|---|---|---|---|
| `results_quality` | borrowings over six months | 1,213 | 0 | 0 | 87 | 2,362 |
| `results_quality` | core profit change | 3,239 | 0 | 0 | 3 | 420 |
| `results_quality` | exceptional items share | 3,554 | 0 | 0 | 2 | 106 |
| `results_quality` | finance cost change | 2,752 | 0 | 0 | 3 | 907 |
| `results_quality` | operating margin change | 2,760 | 0 | 0 | 7 | 895 |
| `results_quality` | other income share | 3,416 | 0 | 0 | 2 | 244 |
| `results_quality` | signs against the headline (the list) | 3,656 | 6 | 0 | 0 | 0 |
| `results_quality` | tax rate change | 3,057 | 0 | 0 | 3 | 602 |
| `balance_sheet` | D/E | 2,988 | 2 | 5 | 0 | 667 |
| `balance_sheet` | D/E change | 2,635 | 2 | 2 | 91 | 932 |
| `balance_sheet` | FCF positive | 2,815 | 1 | 4 | 8 | 834 |
| `balance_sheet` | goodwill share | 3,026 | 0 | 6 | 0 | 630 |
| `balance_sheet` | OCF over profit | 2,711 | 0 | 3 | 8 | 940 |
| `balance_sheet` | receivables gap | 1,127 | 0 | 1 | 0 | 2,534 |
| `valuation` | EV/EBITDA | 2,562 | 2 | 0 | 69 | 989 |
| `valuation` | P/B | 3,286 | 2 | 5 | 0 | 329 |
| `valuation` | P/E | 2,980 | 0 | 1 | 117 | 524 |
| `valuation` | P/E against own median | 1,925 | 73 | 2 | 111 | 1,511 |

Valuation covers 3,622 of the 3,662: 40 releases have no market value in `events.csv` or no
shareholding filing by their price date.

The differences, by name (`compare --differences` lists every one):

- **"Non-Consolidated" against "Standalone".** NSE's older listing labels a standalone filing
  "Non-Consolidated", the integrated one "Standalone". v4's balance-sheet and valuation code matched
  the label, so where the year-earlier filing or a trailing quarter came from the older listing it
  found none; the recompute reads both as standalone. That is most of the "only recomputed" counts:
  91 D/E changes, 117 P/Es, 69 EV/EBITDAs, and through them 111 P/Es against their own median.
- **P/E against its own median** then differs on 73 releases, because the earlier P/Es it is
  measured against differ by the same rule. It is also measured against earlier P/Es of the same
  basis only, consolidated or standalone, where v4 kept one history per company. For the two
  "only v4" releases, JYOTHYLAB and UCOBANK Apr-Jun 2026 (standalone), v4's median took in their
  consolidated P/E of Jan-Mar 2025; the recompute has one earlier standalone P/E, short of the two
  it needs.
- **Borrowings over six months:** 87 releases where both balance sheets are on file and v4 left
  the change blank (48 of them are releases v4 did not judge). Nothing in v4's other numbers
  explains the rest; the recompute reads them, and 3 of them add "borrowings up" to the signs
  (AETHER and SANSERA Jul-Sep 2026, VINCOFE Jan-Mar 2026).
- **A handful of quarters v4 left blank:** for MMTC Apr-Jun 2025 and 2026 and SIEMENS Oct-Dec 2025
  v4 left some quality figures blank though the filings state them; the recompute reads them, and
  their sign lists differ (the other 3 of the 6).
- **Balance sheets not in the harvest:** for 6 releases (ATHERENERG, JSLL, JYOTHYLAB, LLOYDSENGG,
  NMDC, TIMKEN) v4 read a March or September balance sheet whose filing is not in `manifest.csv`;
  the recompute says `not_in_filing`. For AETHER and LXCHEM Apr-Jun 2025, v4's D/E, P/B and
  EV/EBITDA are off the harvested March 2025 balance sheet by 2-21%, as if read from another
  filing; GCSL Jul-Sep 2025's free cash flow sign differs. These three are unexplained.
- **An insurer:** v4 gave STARHEALTH Apr-Jun 2026 a P/E; the recompute does not read an insurer's
  results (as v4 itself did not for the life and general insurers' 33 releases).
- **The sign count:** v4 wrote "2+" as 2; the recompute counts them all. On a flat or unjudged
  headline v4 wrote 0 signs; the recompute writes `not_applicable`, because nothing can read against
  a headline that has no direction.
- **A bank's credit quality:** v4 recorded none for any bank, and its bank rule cannot be read
  back; the recompute writes `not_computed`. An NBFC's (credit cost up a point or more of revenue)
  reproduces v4's 25 of 25.
- **The share count** is the deliberate one: every valuation is struck on the shareholding filing's
  count, not on v4's paid-up-over-face-value or EPS-implied count.

```sh
python -m pytest libraries/tipcheckxbrl
```

The tests run with the network off (a test that opens a connection fails) against thirteen fixture
filings in `tests/fixtures/` — what they are and why each is there is in its `README.md`.
