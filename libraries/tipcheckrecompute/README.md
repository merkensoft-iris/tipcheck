# tipcheckrecompute

The recompute of the 550 companies' releases, `design-report.md` section 2.10: six steps, each
reproducing one of the study's methods (v2-v5) with TipCheck's own code and inputs, labelled
`origin = 'recomputed'`, `study_id = 'recompute:v3v4'`, `version = 'recompute-v3v4/1'` (results
direction: `/3`), and written through `tipcheckstore.save.save_run` — the only writer of answers,
per `docs/store.md`.

So far:

- `pledges` (step 6, the v5 pledge method): the `shareholding` check's measures
  (`promoter_pct`, `promoter_change`, `encumbered_pct_of_promoter`, `encumbered_pct_of_all`,
  `encumbered_change`), read only from the `filing` and `shareholding` tables already in the store.
  No network call, and no other input file.
  The `encumbered_*` measures count the filing's whole promoter encumbrance (`enc_shares`:
  pledged, non-disposal undertaking and other together), as the v5 method does, not the
  pledge alone.
  A filing with no XBRL file or an unparsable encumbrance section is not written; that
  company's run records `partial` with each category and its count as the reason.
  `company_answers` is the method for one company on its own, as the app's card 3 runs it
  (`libraries/tipcheckchecks`): from a date, with each quarter answered only once its file has been
  read and that file among its inputs.
- `shp` (step 6's read of one shareholding XBRL file): v5's `shp_parse.py`, the parse behind every
  `shareholding` row the seed loaded — the promoter and total rows, the encumbrance in either
  taxonomy family and the declaration, with the same `number` / `declared_none` / `no_section`
  status. `fill` completes the row of a filing the seed recorded as not read (`no_file` with a file
  listed, or `parse_error`); a row the seed read is never changed, and `disagreements` says where
  its file reads otherwise.
- `direction` (step 1, results direction): the `results_quality` check's answers, read from
  `financials.csv`, no network. See [Results direction](#results-direction-step-1) below.

Each step reads what it needs from the store (and, where the design says so, the recovered study
files named in `design-report.md`'s table for that step) and writes nothing else may write.

## Results direction (step 1)

Step 1 of design-report.md section 2.10: **results direction** from `financials.csv`, no
network.

Profit against the same quarter a year earlier on the same basis, else the previous quarter;
within ±5% flat. The previous quarter means the one immediately before, on the same basis (its
period end at most 100 days earlier); a release with neither is not answered. Every other
"previous quarter" read — `profit_qoq`, `revenue_qoq`, the loss flag's previous quarter, the
revenue-agreement fallback and acceleration's prior quarter — uses the same limit, on any basis:
where the quarter immediately before has no release, `profit_qoq` and `revenue_qoq` are stored as
`unavailable` with the reason, and the others leave it out. This gives direction, change, a size
bucket, revenue agreement, acceleration and a loss flag for every row of `financials.csv` — the 12
two-period files and the 407 file-less rows included, each one listed with why it could not be
answered rather than guessed.

A release whose filing in the store has figures but does not cover one quarter
(`filing.period_months` other than 3: a half-year, or none where the period is not settled) gets no
direction, and is never a base or a previous quarter for another release, which then falls back as
if that quarter were missing. The store decides which these are (`docs/store.md`,
`period_length_from_filing/1`); there is no list here. Version 1 read their figures as the
quarter's, so the version rose to 2. It is 3 since step 5, whose signs share this answer and its
version, reads the settled length too; this step's own answers did not change with it.

A release this step cannot answer is listed and not written, so a study's answer for it stays. Only
where an earlier recompute's answer is the current one is it replaced, by an answer that has no
direction and no figures and says why; the old one goes to the trail (`docs/store.md`, rule 5).

### Layout

- `financials.py` — reads `financials.csv`; finds the 407 rows with no XBRL file and the 12
  files listed against two periods a year apart (held back per `docs/store.md`'s correction
  rule, since the file's figures belong to the later period).
- `direction.py` — the method itself, pure: no database, no I/O. `compute_company` takes one
  company's rows and returns one `QuarterResult` per row, in order, each either answered or
  carrying the reason it was not.
- `answers.py` — turns an answered `QuarterResult` into the `tipcheckstore.Answer` the save
  routine takes, plus the check's own registration (`results_quality`, version
  `recompute-v3v4/3`, `origin=recomputed`, `study_id=recompute:v3v4`).
- `run.py` — resolves each symbol and filing already in the store, reads from it which filings are
  not one quarter's, writes through `tipcheckstore.save_run`, and collects a `RecomputeReport` of
  what it answered and what it did not, for the acceptance rule ("listed, not guessed").

### Running it

```sh
bin/tipcheck-recompute-results-direction --db data/tipcheck.sqlite \
  --financials <recovered-tree>/breakout-550/financials.csv \
  --report data/recompute-t6-report.json
```

The store must already hold `filing` rows for the releases in `financials.csv` (the seed loads
them); a release with no filing row in the store is reported as unanswered rather than guessed.

### What it does not do

Steps 2–5 of section 2.10 (the reaction session, the price read, market context, XBRL-level
quality/valuation) need day prices or a re-fetch of the XBRL files and are out of scope
here. `quarter_context` is carried through from `financials.csv` as the harvester wrote it; this
step does not re-read the XBRL itself to confirm whether a figure is quarter-only or
year-to-date; it goes by the filing's length in the store.

### Checked against `events.csv`, by name

`v2/report.md` (the method's own writeup) was not recovered, so this step is built from
design-report.md's own description of it (section 2.10, step 1) and then run over the real
`financials.csv` and checked against `events.csv` — the study's own answers for the same 3,662
releases (`docs/store.md`, "the seed loads `events.csv` as the study's own answers"). Running the
full 14,141 rows of `financials.csv` against the committed seed (`seed/2026-12-v2`):

- 12,608 releases recomputed, 1,533 not (407 no file, 143 a file with no profit/revenue/EPS
  extracted, 12 held back as the two-period defect, 40 half-years, 3 whose period is not settled,
  718 with no earlier quarter at all to compare against, 199 with no year-ago or immediately previous quarter on their basis — only an older
  one, such as ABB 2025-09-30 C, whose latest earlier Consolidated release is 2022-06-30 — and 11
  where the base quarter's profit is exactly zero) — matching design-report.md's own
  counts for the 407 file-less rows and the 12 two-period files exactly.
- Of the 12,608 answered, 178 have no release for the quarter immediately before (e.g.
  ABCAPITAL 2019-12-31, whose latest earlier release is 2018-12-31): their `profit_qoq` and
  `revenue_qoq` are `unavailable`, 80 of them read acceleration "n/a" and one loses its loss flag
  from an older quarter. None of them is among `events.csv`'s releases, so the agreement figures
  below are unchanged by it. Another 25 follow a half-year (e.g. HONASA 2025-12-31) and read the
  same way; the 24 of them in `events.csv` read acceleration "n/a" there too.
- Of `events.csv`'s 3,662 releases, 88 are a company's first-ever filing in `financials.csv` (new
  listings such as AEGISVOPAK, BLUESTONE, EMMVEE) — this step leaves them unanswered for the same
  reason `events.csv` itself reads "n/a" for them.
- Of the other 3,574, this step agrees with `events.csv` on `direction` (`profit_dir`) for 98.6%
  (3,525), `size` 98.5% (3,522), `revenue_agrees` 98.6% (3,524) and `acceleration` 96.6% (3,454),
  a release neither of them judges counting as agreement (37 half-years), and on `loss_flag` for
  all 3,530 it answers.

Two rules follow the study's own answers rather than a narrower reading of the method's words:

- **Acceleration** compares this quarter's year-on-year profit change (read regardless of basis,
  as the `profit_yoy` measure is) against the previous quarter's, whichever base each quarter's
  direction used. It reads "n/a" only where either quarter has no year-ago release, the quarter
  immediately before has no release, or it was not answered. ABB's 2026-03-31 and 2026-06-30
  releases are QoQ-based and `events.csv` still reads them faster and slower than the prior
  quarter.
- **The loss flag** reads "loss in quarter or base" when the quarter, its base or the quarter
  immediately before is a loss. 63MOONS's 2025-03-31 release is a profit against a profit a year
  earlier, but 2024-12-31 was a loss, and `events.csv` flags it.

Revenue's own year-on-year and quarter-on-quarter changes are read regardless of basis too:
ABB's 2025-12-31 release reads `profit_base = QoQ` (its 2024-12-31 release was Standalone), but
`events.csv` still reads its `rev_yoy_pct` (5.7083%) against that Standalone release.

Every remaining difference, by cause (counts are direction / size / revenue_agrees /
acceleration):

1. **The study went by the filing's dates: 35 / 35 / 34 / 35.** `events.csv` reads
   `profit_dir = n/a` for 35 releases whose filings carry half-year dates over figures that are the
   quarter's (33 March releases, e.g. COFORGE 2025-03-31, and AXISBANK and IDFCFIRSTB 2025-09-30).
   The store has settled each of them as a quarter, so this step answers them. The releases whose
   figures really are a half-year's are unanswered in both.
2. **The knock-on of those same releases: 9 / 12 / 12 / 69.** The study does not use such a
   release as a base or as a prior quarter either. A year later it falls back to the previous
   quarter (e.g. KNRCON 2026-03-31), and the next quarter's acceleration, or the one after
   that, reads "n/a" (e.g. CGPOWER 2025-06-30).
3. **The study's year-ago base on the other basis, where this step has no base: 5 / 5 / 4 / 10.**
   ABB 2025-09-30 C, FACT 2026-03-31 S, JYOTHYLAB 2025-06-30 S, NMDC 2025-03-31 S and UCOBANK
   2025-06-30 S have neither a year-ago nor an immediately previous release on their own basis
   (ABB's latest earlier Consolidated release is 2022-06-30), so this step leaves them unanswered
   (`no_previous_quarter`), and the quarter after each reads acceleration "n/a". The study
   compared them with the year-ago release on the other basis, and its figure equals what this
   step would read as `profit_yoy` for each.
4. **The prior quarter is a company's first release on a new basis: 0 / 0 / 0 / 6.** ATHERENERG
   2026-09-30, IREDA 2025-06-30, KIRLPNU 2025-03-31, MANYAVAR 2025-03-31, RATNAVEER 2026-06-30
   and TIMKEN 2026-03-31. This step leaves the quarter before unanswered (`no_base`, since it has
   nothing earlier on its basis), so acceleration reads "n/a". The study answered that quarter
   against the other basis and compared the two.

None of these was tuned away. Causes 1-2 are the study leaving out quarters whose figures stand, and
causes 3-4 are the study departing from its own stated rule in ways that are not consistent
across companies.
