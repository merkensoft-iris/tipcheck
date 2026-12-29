# tipcheckrecompute

The recompute of the 550 companies' releases, `design-report.md` section 2.10: six steps, each
reproducing one of the study's methods (v2-v5) with TipCheck's own code and inputs, labelled
`origin = 'recomputed'`, `study_id = 'recompute:v3v4'`, `version = 'recompute-v3v4/1'`, and written
through `tipcheckstore.save.save_run` — the only writer of answers, per `docs/store.md`.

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

Each step reads what it needs from the store (and, where the design says so, the recovered study
files named in `design-report.md`'s table for that step) and writes nothing else may write.
