-- TipCheck results store, schema version 1 (SQLite 3.4x).
-- Five layers: identity, provenance, raw facts (cached), runs and results, evidence and app state.
-- The rules this shape enforces are in docs/store.md; it is the design report's Appendix A.

-- 1. Identity -------------------------------------------------------------
CREATE TABLE company (
  company_id    INTEGER PRIMARY KEY,
  display_name  TEXT NOT NULL,
  sector        TEXT,
  industry      TEXT,
  created_at    TEXT NOT NULL
);
-- Symbols and ISINs change (41 renames in the shareholding set, e.g. PVR -> PVRINOX; an ISIN
-- re-issued on a split, e.g. NAZARA INE418L01021 -> INE418L01047). Every outside identifier is
-- an alias with a validity span, so a tip naming the old symbol still finds the company.
CREATE TABLE company_alias (
  company_id  INTEGER NOT NULL REFERENCES company,
  kind        TEXT NOT NULL CHECK (kind IN ('nse_symbol','isin','bse_code','upstox_key','name')),
  value       TEXT NOT NULL,
  valid_from  TEXT,                 -- ISO date; NULL = not known
  valid_to    TEXT,                 -- ISO date; NULL = still current
  source_id   INTEGER REFERENCES source,
  PRIMARY KEY (kind, value, company_id)
);
CREATE INDEX company_alias_by_company ON company_alias(company_id, kind);

-- 2. Provenance -----------------------------------------------------------
-- One row per thing read: a downloaded file, an API answer, a study file imported once.
-- outcome follows pitstore's ledger: an absent (404) or failed fetch is a row too, never silence.
CREATE TABLE source (
  source_id     INTEGER PRIMARY KEY,
  kind          TEXT NOT NULL,       -- nse_results_xbrl | nse_shp_xbrl | nse_ca_list | upstox_day | nse_bhavcopy | news | study_file
  locator       TEXT NOT NULL,       -- path under data/raw/, a URL, or a study file path
  sha256        TEXT,
  published_at  TEXT,                -- exchange broadcast time, ISO +05:30
  fetched_at    TEXT NOT NULL,
  outcome       TEXT NOT NULL DEFAULT 'content' CHECK (outcome IN ('content','unchanged','absent','failed','refused')),
  detail        TEXT
);
CREATE UNIQUE INDEX source_once ON source(kind, locator, ifnull(sha256,''), fetched_at);

-- 3. Raw facts (the cache of what was pulled; append-only) ----------------
CREATE TABLE filing (
  filing_id     INTEGER PRIMARY KEY,
  company_id    INTEGER NOT NULL REFERENCES company,
  kind          TEXT NOT NULL CHECK (kind IN ('results','shareholding')),
  period_end    TEXT NOT NULL,       -- 2026-09-30 (the studies spell it 2609, Sep-2026 C, 30-SEP-2026, SEP-2026)
  period_months INTEGER,             -- 3 quarter, 6 half, 12 year; NULL for a shareholding filing
  basis         TEXT CHECK (basis IN ('C','S')),   -- consolidated / standalone; NULL for shareholding
  xbrl_format   TEXT,                -- indas | banking | nbfc | insurer | nonindas
  revision      TEXT NOT NULL DEFAULT 'original' CHECK (revision IN ('original','revised')),
  broadcast_at  TEXT,
  board_date    TEXT,
  source_id     INTEGER NOT NULL REFERENCES source,
  UNIQUE (source_id)
);
CREATE INDEX filing_by_company ON filing(company_id, kind, period_end);
CREATE TABLE filing_fact (
  filing_id  INTEGER NOT NULL REFERENCES filing,
  concept    TEXT NOT NULL,          -- revenue | profit | eps | ... (or the XBRL tag)
  context    TEXT NOT NULL,          -- quarter | ytd | instant_end | instant_prev_year
  value      REAL,
  unit       TEXT NOT NULL,          -- INR | INR_per_share | shares | pct
  status     TEXT NOT NULL DEFAULT 'ok',
  PRIMARY KEY (filing_id, concept, context)
) WITHOUT ROWID;
CREATE TABLE shareholding (
  filing_id        INTEGER PRIMARY KEY REFERENCES filing,
  as_of            TEXT,
  total_shares     REAL,
  promoter_shares  REAL,
  promoter_pct     REAL,             -- percent (the filings mix 33.98 and 0.3398; stored as percent)
  public_pct       REAL,
  enc_status       TEXT NOT NULL CHECK (enc_status IN ('number','declared_none','no_section','no_file','parse_error')),
  enc_shares       REAL,
  pledge_shares    REAL,
  ndu_shares       REAL,
  other_enc_shares REAL,
  taxonomy         TEXT
);
CREATE TABLE corporate_action (
  ca_id       INTEGER PRIMARY KEY,
  company_id  INTEGER NOT NULL REFERENCES company,
  ex_date     TEXT NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('split','bonus','dividend','rights','isin_change','merger','other')),
  ratio_num   REAL, ratio_den REAL,  -- split/bonus factor p/q
  amount      REAL,                  -- dividend per share, INR
  detail      TEXT,
  source_id   INTEGER NOT NULL REFERENCES source,
  UNIQUE (company_id, ex_date, kind, source_id)
);
-- Upstox serves candles split/bonus-ADJUSTED as of the fetch, so a pull made before a split and one
-- made after disagree. A pull is never topped up across a corporate action: it is superseded by a
-- full re-pull, which is one of the three changes that keep the prior answer.
CREATE TABLE price_series (
  series_id      INTEGER PRIMARY KEY,
  instrument_key TEXT NOT NULL,      -- NSE_EQ|<ISIN> or NSE_INDEX|Nifty_50
  vendor         TEXT NOT NULL,      -- upstox | nse_bhavcopy
  interval       TEXT NOT NULL DEFAULT 'day',
  adjustment     TEXT NOT NULL CHECK (adjustment IN ('vendor_adjusted','raw')),
  first_date     TEXT,
  last_date      TEXT,
  fetched_at     TEXT NOT NULL,
  source_id      INTEGER REFERENCES source,
  superseded_by  INTEGER REFERENCES price_series
);
CREATE TABLE price_bar (
  series_id    INTEGER NOT NULL REFERENCES price_series,
  session_date TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY (series_id, session_date)
) WITHOUT ROWID;
CREATE TABLE news_item (
  news_id      INTEGER PRIMARY KEY,
  company_id   INTEGER NOT NULL REFERENCES company,
  published_at TEXT NOT NULL,
  subject      TEXT,
  title        TEXT,
  url          TEXT,
  categories   TEXT,                 -- JSON list: ["management exit: CEO/MD/CFO", ...]
  source_id    INTEGER NOT NULL REFERENCES source
);
CREATE INDEX news_item_by_company ON news_item(company_id, published_at);

-- 4. Results (the caching layer) ------------------------------------------
-- One current answer per company, check and subject, updated incrementally: a re-run with the same
-- inputs and check version writes nothing; a new quarter only adds its own subject; the prior answer
-- is kept (result_superseded) only when the check version, the underlying filing (a restatement) or
-- a corporate-action adjustment changed it. No historical replay. check_run is the run log the
-- screens show: a card shows its latest run, with history inside it to navigate further.
CREATE TABLE check_def (
  check_id   TEXT NOT NULL,          -- results_quality, price_reaction, shareholding, breakouts, vs_market,
                                     -- valuation, balance_sheet, risks_news; building blocks: breakout_gates, data_checks
  version    TEXT NOT NULL,          -- '1.0.0' for app code (a parser fix is a new version); 'study:<id>' for an import
  title      TEXT NOT NULL,
  card_order INTEGER,                -- 1..8 on the report; NULL for a building block
  params     TEXT,                   -- JSON: the 5% results band, the 2% price band, 21/63-session windows ...
  code_sha   TEXT,
  PRIMARY KEY (check_id, version)
);
-- One row per run of a check for a company that wrote something. A run that found nothing new writes
-- no row; it only moves last_checked_at on the latest one. The newest row is what a card shows as
-- "the latest run"; older rows are the history it navigates.
CREATE TABLE check_run (
  run_id          INTEGER PRIMARY KEY,
  company_id      INTEGER NOT NULL REFERENCES company,
  check_id        TEXT NOT NULL,
  version         TEXT NOT NULL,
  origin          TEXT NOT NULL CHECK (origin IN ('study_import','recomputed','app')),
  study_id        TEXT,              -- e.g. results-reaction-18-v4-forward; the recompute's method id
  status          TEXT NOT NULL CHECK (status IN ('done','partial','cant_run','failed')),
  reason          TEXT,
  data_as_of      TEXT,              -- last price session / filings-through date it saw
  started_at      TEXT NOT NULL,
  finished_at     TEXT,
  last_checked_at TEXT NOT NULL,     -- moved by a later run that found nothing new
  n_added INTEGER NOT NULL DEFAULT 0, n_overwritten INTEGER NOT NULL DEFAULT 0,
  n_kept  INTEGER NOT NULL DEFAULT 0,  -- prior answers moved to result_superseded
  FOREIGN KEY (check_id, version) REFERENCES check_def
);
CREATE INDEX check_run_by_company ON check_run(company_id, check_id, run_id);
CREATE VIEW latest_run AS
  SELECT r.* FROM check_run r
  WHERE r.run_id = (SELECT max(r2.run_id) FROM check_run r2
                    WHERE r2.company_id = r.company_id AND r2.check_id = r.check_id);
-- The current answer for one subject.
-- subject: 'company' | 'release/2026-09-30/C' | 'breakout/2026-05-15' | 'shp/2026-09-30'
CREATE TABLE result (
  result_id     INTEGER PRIMARY KEY,
  company_id    INTEGER NOT NULL REFERENCES company,
  check_id      TEXT NOT NULL,
  subject       TEXT NOT NULL,
  subject_date  TEXT,                -- for order and chart markers
  version       TEXT NOT NULL,       -- the check version that computed it
  inputs_digest TEXT NOT NULL,       -- sha256 over this subject's inputs and the check's params: the cache key
  run_id        INTEGER NOT NULL REFERENCES check_run,   -- the run that last wrote it (origin, study)
  code          TEXT,                -- followed | ignored | opposed | held | failed | ...
  text          TEXT,
  status        TEXT NOT NULL DEFAULT 'ok' CHECK (status IN (
                  'ok','not_measured','too_recent','held_back','not_in_filing','not_applicable',
                  'not_computed','unavailable','before_price_history')),
  reason        TEXT,
  computed_at   TEXT NOT NULL,
  UNIQUE (company_id, check_id, subject),
  FOREIGN KEY (check_id, version) REFERENCES check_def
);
CREATE INDEX result_by_subject ON result(company_id, check_id, subject_date);
-- What a subject's answer read: the lineage behind "where every number comes from", and how a
-- changed answer is told apart (a revised filing, a superseding price series).
CREATE TABLE result_input (
  result_id INTEGER NOT NULL REFERENCES result ON DELETE CASCADE,
  kind      TEXT NOT NULL CHECK (kind IN ('source','filing','series','result')),
  ref       INTEGER NOT NULL,
  PRIMARY KEY (result_id, kind, ref)
) WITHOUT ROWID;
-- Every number for a subject, long format so a new measure needs no migration.
CREATE TABLE measure (
  result_id INTEGER NOT NULL REFERENCES result ON DELETE CASCADE,
  name      TEXT NOT NULL REFERENCES measure_def,
  value     REAL,
  text      TEXT,
  status    TEXT NOT NULL DEFAULT 'ok' CHECK (status IN (
              'ok','not_measured','too_recent','held_back','not_in_filing','not_applicable',
              'not_computed','unavailable','before_price_history')),
  reason    TEXT,
  PRIMARY KEY (result_id, name)
) WITHOUT ROWID;
CREATE TABLE measure_def (
  name        TEXT PRIMARY KEY,
  label       TEXT NOT NULL,
  unit        TEXT NOT NULL,         -- INR | pct | pp | x | shares | count | date | text
  check_id    TEXT NOT NULL,
  description TEXT
);
-- The small audit trail: a subject's answer as it stood before one of the three named changes
-- replaced it. Any other change (a window that has now passed, a value not yet measurable) just
-- overwrites. Read by the "where every number comes from" panel, never by a card.
CREATE TABLE result_superseded (
  superseded_id INTEGER PRIMARY KEY,
  result_id     INTEGER NOT NULL REFERENCES result,
  why           TEXT NOT NULL CHECK (why IN ('check_version','restatement','ca_adjustment')),
  cause_ref     TEXT,                -- 'version 1.0.0' | 'filing 4412' | 'series 77'
  run_id        INTEGER NOT NULL REFERENCES check_run,   -- the run that had written the kept answer
  replaced_by_run INTEGER NOT NULL REFERENCES check_run, -- the run that replaced it
  version       TEXT NOT NULL,
  inputs_digest TEXT NOT NULL,
  code TEXT, text TEXT, status TEXT NOT NULL, reason TEXT,
  measures      TEXT NOT NULL,       -- JSON {name: [value, text, status, reason]} as it was
  inputs        TEXT NOT NULL,       -- JSON [[kind, ref], ...] as it was
  corrections   TEXT NOT NULL,       -- JSON [{name, action, as_imported, corrected, rule, why,
                                     --   evidence, source_ref}, ...]: its import_correction rows
  computed_at   TEXT NOT NULL,
  replaced_at   TEXT NOT NULL
);
CREATE INDEX result_superseded_by_result ON result_superseded(result_id);
-- What the one-time load corrected. The measure row holds the corrected value; this row holds the
-- study's value, the rule that changed it and the evidence the rule used.
CREATE TABLE import_correction (
  correction_id INTEGER PRIMARY KEY,
  result_id     INTEGER NOT NULL REFERENCES result,
  name          TEXT NOT NULL REFERENCES measure_def,   -- shares | market_value | pe | pb | ev_ebitda ...
  action        TEXT NOT NULL CHECK (action IN ('corrected','held_back','checked_unchanged')),
  as_imported   REAL,
  corrected     REAL,                -- NULL when held back instead
  rule          TEXT NOT NULL,       -- 'share_count_from_shp/1'
  why           TEXT NOT NULL,       -- in words, with the counts
  evidence      TEXT,                -- JSON: the shareholding filing, the corporate actions applied
  source_ref    TEXT NOT NULL        -- the study file and row the value came from
);
CREATE INDEX import_correction_by_result ON import_correction(result_id);

-- 5. Evidence and app state -----------------------------------------------
-- The fixed, dated "what this has meant before" lines.
CREATE TABLE evidence (
  evidence_id  TEXT PRIMARY KEY,
  check_id     TEXT NOT NULL,
  applies_when TEXT NOT NULL,        -- the finding code or bucket this line is shown for
  statement    TEXT NOT NULL,
  rate REAL, n INTEGER, base_rate REAL,
  universe     TEXT,                 -- '550 stocks, 2018-2026' | 'NSE, 2014-2025'
  study_id     TEXT NOT NULL,
  source_ref   TEXT NOT NULL,        -- results-reaction-18-v4/answer.md:31
  pack_version TEXT NOT NULL         -- 'dec-2026'
);
CREATE TABLE saved_check (
  saved_id     INTEGER PRIMARY KEY,
  company_id   INTEGER NOT NULL REFERENCES company,
  created_at   TEXT NOT NULL,
  refreshed_at TEXT,
  tip_said_by  TEXT,
  tip_words    TEXT,
  note         TEXT
);
CREATE TABLE saved_check_claim (
  saved_id   INTEGER NOT NULL REFERENCES saved_check,
  claim_code TEXT NOT NULL,          -- results_strong | big_investor_buying | breaking_out | cheap | ...
  PRIMARY KEY (saved_id, claim_code)
);
-- A saved check remembers which answers it showed (and their version and inputs), so opening it
-- later can say what changed since; it keeps no copy of the values ("export a check" does that).
CREATE TABLE saved_check_result (
  saved_id      INTEGER NOT NULL REFERENCES saved_check,
  result_id     INTEGER NOT NULL REFERENCES result,
  version       TEXT NOT NULL,
  inputs_digest TEXT NOT NULL,
  computed_at   TEXT NOT NULL,
  PRIMARY KEY (saved_id, result_id)
);
CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
