# The TipCheck store

The database is the caching layer: the checks' answers are kept so a company opens instantly, and a
later run **updates the same database** rather than building a second one. This page is what a
later slice needs; it does not assume you have read the design report it came from.

One SQLite file per installation, `tipcheck.sqlite`, in the gitignored data folder. The schema is
`libraries/tipcheckstore/src/tipcheckstore/schema.sql`, versioned by `PRAGMA user_version` and
migrated a version at a time by `migrate.py`. A file written by a newer TipCheck is refused rather
than opened.

## The shape: five layers in one file

```
 identity        company ── company_alias (nse_symbol | isin | upstox_key | bse_code, dated)
 provenance      source  (every file, API answer and study file read: sha256, fetched_at, outcome)
 raw facts       filing ── filing_fact      shareholding      corporate_action
 (cached)        price_series ── price_bar   news_item
 results         check_def ── check_run  (the run log a card shows, and the history inside it)
 (the cache)     result  (one current answer per company, check and subject)
                   ├── measure           (every number, long format, with a status)
                   ├── result_input      (what it read: the lineage behind every number)
                   ├── result_superseded (the prior answer, only after one of three changes)
                   └── import_correction (what the one-time load corrected, and why)
 evidence, app   evidence (the dated "what this has meant before" pack)
                 saved_check ── saved_check_claim ── saved_check_result
```

### Keys

| Table | Key | Why |
|---|---|---|
| `company` | `company_id` | TipCheck's own id, because every outside identifier changes |
| `company_alias` | (`kind`, `value`, `company_id`) with `valid_from`/`valid_to` | PVR finds PVRINOX; NAZARA's two ISINs carry their dates. `valid_to` empty means still current |
| `source` | unique (`kind`, `locator`, `sha256`, `fetched_at`) | a failed or absent fetch is a row, never silence. An absent XBRL file gets **one** canonical locator, `(no XBRL file) <SYMBOL> <period_end> <basis>`; two spellings of it double-load the filing |
| `filing` | `filing_id`, unique on `source_id` | one filing per file. Results filings are unique on (company, period_end, basis); a shareholding filing is unique only on its file |
| `filing_fact` | (`filing_id`, `concept`, `context`) | |
| `shareholding` | `filing_id` | |
| `check_def` | (`check_id`, `version`) | a parameter or parser change is a **new version**, not an edit |
| `check_run` | `run_id`; view `latest_run` | the run log |
| `result` | unique (`company_id`, `check_id`, `subject`) | **one current answer per subject** |
| `measure` | (`result_id`, `name`), `name` defined in `measure_def` | long format, so a new number needs no migration |

`subject` is one of `company`, `release/2026-09-30/C`, `breakout/2026-05-15`, `shp/2026-09-30`.
`subject_date` orders a card and marks a chart: for a release it is the period end, for a breakout
the breakout date.

### The status vocabulary

On `result`, `measure` and `filing_fact`, one closed list, with the reason in words beside it:

`ok`, `not_measured`, `too_recent`, `held_back`, `not_in_filing`, `not_applicable`,
`not_computed`, `unavailable`, `before_price_history`.

A number that is not there says **which kind** of not-there it is. It is never 0 and never an empty
string — "not measured" and "nothing happened" are different answers and the screens say so.

A run's own status is `done`, `partial`, `cant_run` or `failed`.

### Design rules

- Money in **rupees**, percent as **percent**, times ISO 8601 with **`+05:30`**. The study files mix
  Rs lakh with rupees inside one record and write a share as both `33.98` and `0.3398`; the load
  converts once.
- Raw layers are **append-only**: a revision is a new `filing` row beside the original. One row is
  completed rather than added to: a `shareholding` row the seed could only record as not read
  (`enc_status` `no_file` with a file listed, or `parse_error`) is filled when the app's shareholding
  check reads that file (`tipcheckrecompute.shp.fill`). A row that was read is never changed.
- A **failed fetch is a `source` row**, never a data row and never silence.
- The Upstox login token is never in the database, `raw/` or `exports/`, and never on disk in the
  clear. It belongs in the OS keychain (Electron's `safeStorage`): the app keeps only the sealed
  bytes, in `credentials/` under its userData (`incubation/tipcheck/README.md`, Upstox sign-in).
- One database file per installation.

## How a re-run updates the store

`libraries/tipcheckstore/src/tipcheckstore/save.py` is the **only** writer of `result`, `measure`,
`result_input`, `result_superseded` and `check_run`. Nothing else may write them.

An older quarter's filing does not change, so its answer need not be written again every time a
check runs. Per subject:

1. The check computes the subject's **inputs digest**: a sha256 over the ids and content
   fingerprints of the filings, price series and sources it read for that subject, plus the check's
   `params`.
2. **Same version, same digest: nothing is written.** The cache hit. Note that the digest is over
   the *inputs*: a re-run with the same inputs skips even if the code would now produce a different
   number, which is exactly what makes a version bump the way to change an answer.
3. **No answer yet for the subject** — a new quarter, a new breakout: it is **added**, and older
   subjects are untouched. That is the incremental update.
4. **The digest changed for any other reason** — a three-month window has now passed, a value that
   was not yet measurable now is: the answer is **overwritten in place**. What it replaced was "not
   yet", not a different answer, so nothing is kept.
5. **The prior answer is kept** in `result_superseded`, then overwritten, only when one of three
   things replaced it:
   - **a new check version** — its code or parameters changed; a filings-parser fix counts here;
   - **a restatement** — the subject now reads a different filing for the same company, period and
     basis;
   - **a corporate-action adjustment** — the subject now reads a price series that supersedes the
     one it used (a full re-pull after a split or bonus).

   The kept row carries the answer as it stood: its measures, its inputs and its
   `import_correction` rows (the study's value, the corrected one, the rule, the reason and the
   evidence), so a corrected study answer keeps the record of what was corrected and why.
6. **Each run that writes something, or that is not `done` (`partial`, `cant_run`, `failed`), is
   one `check_run` row** with its counts (added / overwritten / kept — all zero when nothing was
   written), its status and its reason. A `done` run that found nothing new writes **no row**, even
   if it carries a reason; it moves `last_checked_at` on the latest one, so a card can say "checked
   25 Jan, nothing new". This is how a run that answered nothing because it genuinely could not —
   a new quarter whose filing has no XBRL file, say, while every other subject is a cache hit —
   still shows up as the latest run with its reason, rather than leaving an older `done` row
   showing and the reason lost.
7. **What a card shows:** the current answers, the latest run in its header (`latest_run`: when,
   which version, what it added, overwrote and kept), and a **History** control inside it listing
   the earlier runs newest first. Opening a run shows the answers it changed and, for an answer
   kept under one of the three reasons, the prior answer beside the current one with why. An answer
   overwritten under rule 4 shows the event but not the old placeholder.
8. **Imported study answers** are `result` rows written by `study_import` runs, version
   `study:<study-id>`. The first `recomputed` or app run of the same check is a version change, so
   the study's answer moves into the trail, with its import corrections, and stays as the
   regression target.
   The reverse never happens: a `study_import` run (a seed loaded again, or a newer one) skips a
   subject whose current answer a `recomputed` or app run wrote.
9. **A saved check** records which answers it showed, with their version and digest, so opening it
   later can say what changed since.
10. **A new check version** makes every company's answers for that check stale; they are recomputed
    when the company is next opened.

**There is no historical replay.** The store cannot answer "what would the check have said on
1 March?" and is not meant to; point-in-time questions belong to the study harness and
`trader-essence`'s `pitstore`. The trail stays small: at most one row per answer per version
change, restatement or split.

## What is cached and what is computed at read time

| Thing | Kept in | Refreshed when |
|---|---|---|
| Results and shareholding XBRL, parsed facts | `data/raw/nse/`; `filing`, `filing_fact`, `shareholding` | a new or revised filing is listed; a revision is a new row |
| Corporate actions | `corporate_action` | every pull — a new split invalidates the price series |
| Upstox day bars and benchmarks | `data/raw/upstox/`; `price_series`, `price_bar` | topped up from the last day; a mismatch or a split since the last pull forces a **full re-pull as a new series**, because Upstox re-adjusts its history on a split |
| NSE bhavcopy day bars, whole market (`vendor = nse_bhavcopy`, `adjustment = raw`) | `data/raw/nse/bhavcopy/`; `price_series`, `price_bar` | one file per session, loaded by `bin/tipcheck-bhavcopy`; a date already held is not re-asked for, `--refetch` picks up a correction and its bars replace the date's — see `libraries/nsebhavcopy/README.md` |
| The whole market's closes since 2018, and the average and median stock | `market.sqlite`, **not the store** | a folder of NSE's files is loaded by `bin/tipcheck-market`, which works every average out again — see `libraries/tipcheckmarket/README.md`. An answer that read them names one `source` row (`nse_market_average`), whose sha256 is of the averages themselves |
| News | `data/raw/nse/announcements/`; `news_item` | topped up: the company's items from every copy of NSE's announcements feed held, at each run of risks and news (`libraries/tipcheckchecks/README.md`) |
| Check answers | `result`, `measure` | per subject, when its digest or the check version changes |
| The evidence pack | `evidence` | a new `pack_version` |

### The evidence pack

The "what this has meant before" lines are a fixed, dated measurement (Phase 1 call 7 (a)), not a
truth. A pack is its lines, one `evidence` row each — the card and finding it is shown for, the
statement, the rate, **`n`, the cases behind it**, the universe, and the study with the file and line
it was read off — and a header, `libraries/tipcheckstore/src/tipcheckstore/evidence-<version>.json`,
that fixes them: its version, the date it was measured, what it was measured from, and the sha256 and
count of the lines file. `dec-2026`, measured 14 Dec 2026, is the seed pack's own `evidence.csv`,
named by its sha256 rather than copied. `evidence.read_pack` refuses lines that are not the header's,
or a card's line with no `n`, before anything is written; `evidence.load_pack` writes them and records
`evidence_pack` and `evidence_pack_dated` in `schema_meta`, and loading it again changes nothing. A
new measurement is a new header with its own version, date and lines; a pack is never edited.

Each card shows one line, with its `n` and the pack's version and date (`read.meant_before`). Results
quality picks its line by what it found, and says why none applies where the studies measured
nothing like it; the balance sheet shows the line for its finding, borrowings over equity, and says
why none applies where that is not known; the valuation shows the trailing P/E's line, and says why
none applies where the latest release has no P/E. How price took past results picks the line for a sector that moved with the results, or
against them, on the latest judged release's reaction session, read beside the studies' base rate; the base rate
alone where the sector did neither. Breakouts shows two, how many held and how they did against the
average stock, and says why neither applies to a stock that trades too thinly for the study. The other
cards show the studies' plain answer for the card until their own check picks one.

**Computed at read time, never stored:** the tallies ("with 1, barely 5, against 2 of 8", "beat the
Nifty 3 of 6"), the latest-quarter pick, rupee-crore display, pledged share from shares held, the
change since the previous filing, how much of each kind of data is held (`read.held`), and the
comparison pivot. The tallies are read-time *on purpose*:
whether the breakout's own release counts flips PVRINOX's verdict, so the counting rule is one
visible query over stored labels rather than a stored number.

## Where the data lives

```
<TipCheck data folder>/                 gitignored as a whole (repo: /data/); packaged app:
                                        Electron's userData
  tipcheck.sqlite                       the store, WAL mode
  market.sqlite                         the market's closes and averages; made again from NSE's files
  raw/
    upstox/day/<instrument>/<fetched_at>.json.gz   each API answer as served
    nse/results-xbrl/<SYMBOL>/<file>.xml
    nse/shp-xbrl/<SYMBOL>/<file>.xml
    nse/corporate-actions/<date>.json
    nse/reg1-ind/REG1_IND<DDMMYY>.csv    NSE's surveillance file, one per session asked for
    nse/equity-list/EQUITY_L.<date>.csv  NSE's list of equities, at most one a day
    nse/announcements/Online_announcements.<fetched>.xml   each copy of NSE's announcements feed
    nse/bhavcopy/<date>.csv        a file NSE corrected later: <date>.corrected-<fetch time>.csv
  exports/<symbol>-<date>.tipcheck.csv|json
  seed/<seed-version>/                  the pack the database was built from
```

The raw folder makes the database rebuildable: delete `tipcheck.sqlite`, reload the seed, re-parse
the raw files, re-run the checks. Only saved checks, the run log and the audit trail would be lost.

## The seed, and `share_count_from_shp/1`

`seed/<version>/` is committed: one CSV per table, a `MANIFEST.json` saying what each input file was
(path, sha256, bytes, study id) and a `SHA256SUMS`. The loader checks the sums before reading a row,
and runs every answer through the save routine as `study_import` runs — which is why **loading the
seed twice writes nothing and adds no run**. A load is one transaction: whole, or not at all.

Building the pack twice from the same inputs gives a byte-identical `SHA256SUMS`: tables are sorted,
keys are assigned in a fixed traversal order, and nothing records the wall clock. The manifest
carries the builder's own `generator_sha256`, so changing the builder changes the pack — rebuild it
in the same commit.

### The correction rule

Sixteen of the 15 companies' releases were valued by the study on a share count implied from profit
divided by EPS. Where that count disagrees with the company's own shareholding filing, the
valuation is wrong by exactly that ratio — NAZARA's July-September 2025 release reads a P/E of
**29.0** on the EPS-implied 79.9M shares, and **134.4** on the 370.5M its filing reports after its
4:1 bonus-and-split.

`share_count_from_shp/1`, in `libraries/tipcheckseed/src/tipcheckseed/correct.py`:

1. Take the share count from the latest shareholding filing whose `as_of` is **on or before** the
   price date.
2. Multiply it by any split or bonus with an ex-date **after that `as_of` and up to** the price
   date. (The actions are the study's own, carried over from
   `results-reaction-18-v4/scripts/factors.py:15`.)
3. **Within 1%**, the study's number stands and the check is recorded as `checked_unchanged`.
4. **Outside 1%**, the share count, market value, P/E and P/B are corrected — they all scale with
   the count — and **EV/EBITDA and P/E-against-own-history are held back**, because putting those
   right needs EBITDA, net debt and a corrected P/E history the study's row does not carry.
5. A valuation whose **price is not in the file** cannot be checked this way at all. The 550's
   releases come from `events.csv`, which carries the valuation but not the close it was struck on,
   so their P/E, P/B, EV/EBITDA and market value load `held_back` with that reason. The recompute
   prices them again under the same rule.

Every outcome — corrected, held back or checked and unchanged — is one `import_correction` row with
the study's value, the corrected one, the rule, the reason in words and the evidence (the filing
and the actions used). Nothing is silently changed, and nothing is silently left wrong. When a
later run supersedes the corrected answer, its corrections move into the `result_superseded` row
with it (rule 5 above), so the record outlives the answer it was made for.

### How long a period a filing covers: `period_length_from_filing/1`

The harvest took each results filing's main reporting period as the quarter without checking its
length, so some half-years were first imported as quarters. The filing's dates do not settle it
alone: 35 filings carry half-year dates over figures that are the quarter's. So
`libraries/tipcheckseed/src/tipcheckseed/period_lengths.csv` lists every filing that had to be
settled, with its class and evidence, and `periods.py` beside it applies the list:

| Class | Filings | In the store |
|---|---|---|
| `half_year` (or `full_year`, none so far) | 40 | `period_months` 6 (12). The filed figures are in `filing_fact` context `ytd`; the `quarter` ones have no value and read `not_in_filing` |
| `quarter` | 35 | Unchanged, and recorded as checked |
| `held_back` | 3 | `period_months` NULL and the figures `held_back`: nothing on file settles what they cover |

The build stops on a listed row that is not exactly one filing, and on a harvest `quarter_context`
it does not know. Each outcome is recorded with the figure first imported: as `import_correction`
rows on the release's `results_quality` answer, or, for the six filings no study answered, as a
`source` row located `(period length settled) …`.

No answer's figures changed. The studies had left these releases unjudged, and the four answers
that gave a wrong reason for it now give the right one. Later releases that a study compared with
the previous quarter, because the year-ago one was missing, keep the study's answers in a store as
they are until someone runs the recompute (`tipcheckrecompute`). The recompute then never uses one of
these filings as a base or a previous quarter, so such a release falls back further or goes
unanswered (`libraries/tipcheckrecompute/README.md`). The answers read from the XBRL files take the
settled length from the store too (`libraries/tipcheckxbrl/README.md`).

**What a card shows for such a quarter is decided when it is read, by one switch**,
`SHOW_DERIVED_QUARTER` in `libraries/tipcheckstore/src/tipcheckstore/quarter.py`. On, as it is,
revenue and profit are the half-year less the quarter before it on the same basis, labelled
"half-year less June; worked out, not reported" (or whichever quarter it was), and `not_in_filing`
where that quarter is not on file. Off, they read `not_in_filing`. Either way EPS is
`not_in_filing`, and so is every figure of the three held-back filings, with the reason that their
period is not settled. Nothing worked out this way is stored, and nothing is judged, compared or
counted from it.

Loading a newer pack into a store that already holds an older one updates the filing's length, its
facts and the affected study answers in place, and leaves prices and everything the app wrote alone.
The app does this at start when its pack is newer than the store's (`sidecar/README.md`).

## What the seed holds, and what it cannot

Loading `seed/2026-12-v2` into a fresh database gives 1,004 companies, 14,129 results filings,
15,318 shareholding filings and 30,364 answers, with reaction labels 1,147 followed / 1,226 ignored
/ 782 opposed and 510 not judged.

Two gaps are in the data, not in the code, and the store says so rather than hiding them:

- **Eight companies are missing against the design report's count of 1,012.** They appear only in
  the dividend and corporate-action event lists (`div_events.csv`, NSE's own action list), which
  were never recovered — only their row counts survived. Everything the recovered files do carry
  reproduces exactly, including the counts that would move if the company grouping itself were
  wrong: 1,100 ISIN aliases, 84 companies carrying two, 59 symbol aliases beyond one per company.
  Loading those lists later adds companies; it changes nothing already in the store.
- **Twelve results rows are held back.** Twelve XBRL files are listed against two periods a year
  apart with the same figures on both rows. The figures belong to one period, so the file loads
  against the later one and the earlier row is a `source` row with `outcome = 'refused'` and the
  reason, rather than a filing with a wrong profit on it.
