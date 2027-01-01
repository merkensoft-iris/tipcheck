# nsebhavcopy

NSE's daily bhavcopy: one file per session with every security's open, high, low, close and volume.
This fetches it, keeps it raw, and parses it into the store's `price_series` and `price_bar`. Its
parser also reads the files NSE published before 8 July 2024; the whole market's history is not for the
store, and `libraries/tipcheckmarket` loads it into a file of its own.

```sh
bin/tipcheck-bhavcopy --data data --db data/tipcheck.sqlite --from 2026-09-07 --to 2026-09-11
```

The store must exist already (`bin/tipcheck-load-seed` makes it). The exit code is 0 when every date
was loaded, held or absent; 1 when one failed or NSE refused; 2 when the dates or the store asked for
cannot be used.

| Module | What it is |
|---|---|
| `fetch.py` | One GET, its pacing, and what each answer means. `http_get` is the only function that opens a socket, and it is a parameter of `Client`, so tests pass their own |
| `parse.py` | The CSV into bars, with every row that gives none counted under a reason |
| `load.py` | The raw files, the `source` rows and the bars |

## The file

`https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_<YYYYMMDD>_F_0000.csv.zip`, the
"CM-UDiFF Common Bhavcopy Final" of NSE's all-reports page.

NSE retired an older layout, `cm<DDMONYYYY>bhav.csv`, on 8 July 2024. `parse_csv` reads both, and tells
them apart by the header. Columns are found by name; a file without the ones needed is a failure, not a
guess. **The fetch asks only for the newer one**: dates before 2024-07-08 are refused, in words, before
any request.

The parser has been run over NSE's real files of both layouts, 2018 to November 2026, with no row it
could not read. **The fetch has never succeeded live.** On 29 December 2026 NSE accepted its connection and
sent no answer before the time limit, twice.

## Which rows become bars

One series per `NSE_EQ|<ISIN>`, `vendor = nse_bhavcopy`, `adjustment = raw`: prices as traded, with no
split or bonus adjustment. A split that re-issues the ISIN therefore starts a new series.

| Series | |
|---|---|
| `EQ`, `BE`, `BZ` | **Kept.** The main board's shares and ETFs: normal settlement, trade-for-trade, and trade-for-trade for companies that broke listing rules. A share moves between them, so keeping only `EQ` would leave holes in its record |
| `SM`, `ST`, `SZ` | Left out: the SME board, which trades in large lots and would pull a whole-market average towards companies an ordinary investor rarely buys |
| everything else | Left out: bonds, government securities, REIT and InvIT units, block deals |

Two kinds of row inside the kept series give no bar either: a **rights entitlement** (NSE trades them
in `BE` for a few days; the ISIN's security-type digits are `20`) and a security with **no trade that
day**. The raw file keeps every row whatever is left out here.

**One ISIN with two rows on a day:** `EQ` is taken before `BE` before `BZ`; within one series, the row
with the larger volume, then the first symbol by alphabet. The order of rows in the file never decides.

**A row that does not parse** (a missing or impossible price, a bad ISIN, the wrong number of cells) is
counted, and named by line number in the output and in the `source` row's `detail`.

## What each answer means

Every fetch that is not already held leaves a `source` row, `kind = nse_bhavcopy`.

| NSE's answer | Outcome | The run |
|---|---|---|
| a zip with one CSV, dated the day asked for | `content` | goes on |
| the same bytes as the file held (`--refetch`) | nothing written | goes on |
| 404 | `absent`: a holiday, or not published yet. No bars | goes on |
| a file dated another day, or not this layout | `failed`; the file is not kept, its sha256 is on the row | goes on |
| a time-out or a 5xx, twice; a dropped connection; anything else unusable | `failed` | **stops** |
| 401, 403, 429, a redirect, or a web page where a zip was expected | `refused` | **stops** |

A refusal is final. There is no second way in here: no cookies, no browser headers, no other host.

Requests go one at a time, each at least 3 seconds after the last one ended, with a 30-second limit
and one retry, only after a time-out or a 5xx.

Every calendar date in the range is asked for, weekends included, because NSE holds sessions on some
of them and there is no holiday list here. A date still absent 7 days on is taken as settled and not
asked for again. An answer that only repeats the date's last one (still absent, the same wrong file)
adds no row.

## Raw files, corrections and order

The CSV is written once to `raw/nse/bhavcopy/<date>.csv`, byte for byte as it was in the zip, and is
on disk before its rows are committed. A run that dies in between is finished from the disk by the
next one. Deleting the database and running the same dates again rebuilds the bars the same way,
without asking NSE.

A date already held is not asked for again. `--refetch` asks anyway, to pick up a correction. If NSE
then serves different bytes, the first file stays and the new one goes beside it as
`<date>.corrected-<fetch time>.csv`. **The bars follow the newest file**: the date's bars become
exactly what it says, so a row it dropped loses its bar.

Dates can be loaded in any order; `first_date` and `last_date` are read back from the bars. A series'
`fetched_at` is when its bars last changed, which is how a check that read them knows to look again,
and `source_id` is the file that changed them.

```sh
python -m pytest libraries/nsebhavcopy
```

The suite runs on small hand-made files in NSE's column layout, and fails if a test reaches past loopback.
