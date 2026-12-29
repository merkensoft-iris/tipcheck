# tipcheckrecompute

The recompute of the 550's releases (design-report.md section 2.10) — step 1 only: **results
direction** from `financials.csv`, no network.

Profit against the same quarter a year earlier on the same basis, else the previous quarter;
within ±5% flat. This gives direction, change, a size bucket, revenue agreement, acceleration
and a loss flag for every row of `financials.csv` — the 12 two-period files and the 407
file-less rows included, each one listed with why it could not be answered rather than guessed.

## Layout

- `financials.py` — reads `financials.csv`; finds the 407 rows with no XBRL file and the 12
  files listed against two periods a year apart (held back per `docs/store.md`'s correction
  rule, since the file's figures belong to the later period).
- `direction.py` — the method itself, pure: no database, no I/O. `compute_company` takes one
  company's rows and returns one `QuarterResult` per row, in order, each either answered or
  carrying the reason it was not.
- `answers.py` — turns an answered `QuarterResult` into the `tipcheckstore.Answer` the save
  routine takes, plus the check's own registration (`results_quality`, version
  `recompute-v3v4/1`, `origin=recomputed`, `study_id=recompute:v3v4`).
- `run.py` — resolves each symbol and filing already in the store, writes through
  `tipcheckstore.save_run`, and collects a `RecomputeReport` of what it answered and what it did
  not, for the acceptance rule ("listed, not guessed").

## Running it

```sh
bin/tipcheck-recompute-results-direction --db data/tipcheck.sqlite \
  --financials <recovered-tree>/breakout-550/financials.csv \
  --report data/recompute-t6-report.json
```

The store must already hold `filing` rows for the releases in `financials.csv` (the seed loads
them); a release with no filing row in the store is reported as unanswered rather than guessed.

## What it does not do

Steps 2–6 of section 2.10 (the reaction session, the price read, market context, XBRL-level
quality/valuation, pledges) need day prices or a re-fetch of the XBRL files and are out of scope
here. `quarter_context` is carried through from `financials.csv` as the harvester wrote it; this
step does not re-read the XBRL itself to confirm whether a figure is quarter-only or
year-to-date.

## Checked against `events.csv`, by name

`v2/report.md` (the method's own writeup) was not recovered, so this step is built from
design-report.md's own description of it (section 2.10, step 1) and then run over the real
`financials.csv` and checked against `events.csv` — the study's own answers for the same 3,662
releases (`docs/store.md`, "the seed loads `events.csv` as the study's own answers"). Running the
full 14,141 rows of `financials.csv` against the committed seed (`seed/2026-12-v1`):

- 12,848 releases recomputed, 1,293 not (407 no file, 143 a file with no profit/revenue/EPS
  extracted, 12 held back as the two-period defect, 720 with no earlier quarter at all to compare
  against, 11 where the base quarter's profit is exactly zero) — matching design-report.md's own
  counts for the 407 file-less rows and the 12 two-period files exactly.
- Of `events.csv`'s 3,662 releases, 88 are a company's first-ever filing in `financials.csv` (new
  listings such as AEGISVOPAK, BLUESTONE, EMMVEE) — this step leaves them unanswered for the same
  reason `events.csv` itself reads "n/a" for them.
- Of the other 3,574, this step's `direction` agrees with `events.csv`'s `profit_dir` on 97.2%
  (3,473), `size` on 97.1%, `revenue_agrees` on 97.2%, `loss_flag` on 98.6%, and `acceleration` on
  93.4%.

Two differences worth naming, found while checking this step's numbers against `events.csv`'s:

- **Revenue's own year-on-year change is read regardless of basis.** ABB's 2025-12-31 release
  reads `profit_base = QoQ` (its 2024-12-31 release was Standalone, not Consolidated) but
  `revenue_agrees` still reads against that Standalone release's revenue, same as `events.csv`'s
  own `rev_yoy_pct` for it (5.7083%). This step does the same: only the profit comparison that
  decides direction requires the current release's own basis; revenue's year-on-year and
  quarter-on-quarter changes do not.
- **All 27 of the remaining real disagreements (not counting the 74 where `events.csv` itself
  reads "n/a") are a YoY-vs-QoQ disagreement, not a wrong number.** For every one of them, this
  step's *other* base's own change agrees with `events.csv`'s chosen figure almost exactly - for
  example COHANCE's 2026-09-30 release: this step reads `profit_base = YoY` (-97.99%, "down"),
  `events.csv` reads `profit_base = QoQ` (+105.02%, "up") - and this step's own `profit_qoq`
  measure on that same release is 105.02%, matching `events.csv`'s number. So the lost code read
  the same filings this step does; it chose the other base. The disagreements are concentrated in
  the two most recent quarters in `financials.csv` (16 at 2026-09-30, 8 at 2026-03-31, 3 at
  earlier quarters) - a pattern this step's rule ("YoY if the same quarter a year earlier exists
  on the same basis, else the previous quarter") does not reproduce, and `v2/report.md`'s absence
  means the actual tie-break cannot be confirmed rather than guessed into matching.

Neither difference was tuned away - this step keeps its own rule (stated in the method's own
words at the top of `direction.py`) and names where it parts from `events.csv` instead.
