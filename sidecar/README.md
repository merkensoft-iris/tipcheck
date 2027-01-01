# tipchecksidecar

The TipCheck sidecar: the store's read queries served to the desktop app over loopback HTTP, the
refresh of day prices from Upstox, and the run of the checks. A thin entry over
`libraries/tipcheckstore`, `libraries/upstoxday` and `libraries/tipcheckchecks` — it holds no query
of its own and computes no answer. It writes to the store at start, when the store's own loader loads
a seed pack and the evidence pack; on the two refresh routes, which reach Upstox and write only
prices; and through a run of the checks, which reaches NSE's archive through nsefilings and writes
answers with the libraries' save routine. The Electron app's main process starts it, owns its
lifecycle and is its only client (`incubation/tipcheck/README.md`).

```sh
TIPCHECK_SIDECAR_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))') \
  bin/tipcheck-sidecar --db data/tipcheck.sqlite --seed seed/2026-12-v2
# {"event":"ready","port":53121}
```

## The contract

| | |
|---|---|
| Bind | `127.0.0.1:0` — the OS picks the port; loopback only, there is no host option |
| Ready | one line on stdout, `{"event":"ready","port":N}`, once bound; every other line goes to stderr |
| Token | `TIPCHECK_SIDECAR_TOKEN`, at least 32 characters, read from the environment and removed from it. Not a command-line flag: the process list shows arguments to every local user |
| Auth | every request but `GET /health` carries `X-Sidecar-Token`, checked with `hmac.compare_digest`; without it, 401 and nothing is read. No CORS headers, so a web page that finds the port can read nothing |
| Stop | `POST /shutdown` (with the token); SIGTERM; or, with `--watch-stdin`, its stdin closing — the app's process dying closes it, so the sidecar never outlives the app |

| Route | Answer |
|---|---|
| `GET /health` | open: `{"status":"ok","store":{"state","reason","seed_version","built_from_seed","seconds"}}` |
| `POST /shutdown` | `{"status":"shutting_down"}`, then exits 0 |
| `GET /companies?q=<text>` | `read.find_company`: symbol, ISIN or name prefix, old aliases included; at most 50, with `more` |
| `GET /companies/<id>` | the company and its dated aliases |
| `GET /companies/<id>/report` | `read.report` — the eight cards in order — plus `cards` (the order) and `latest_runs` |
| `GET /companies/<id>/held` | `read.held`: for each kind of data, how many, from when to when and when last fetched; for prices also the last request to Upstox and how it ended, the prices of the Nifty and of the company's own sector index, and `pulls`: what the app fetches after the company's prices, in order, with `no_sector_index` saying why when there is none |
| `GET /companies/<id>/cards/<card>` | one of the eight cards |
| `GET /companies/<id>/latest-runs` | `read.latest_runs`: every check's latest run |
| `GET /companies/<id>/history/<check>` | `read.history`: the check's runs newest first, each with the answers it wrote and any prior answer kept |
| `POST /companies/<id>/prices/refresh` | `upstoxday.refresh` for the company's current ISIN; needs `X-Upstox-Token` too |
| `POST /benchmarks/<name>/prices/refresh` | the same for `niftybees`, `nifty-50` or a sector index, such as `nifty-it` (`upstoxday.SECTOR_INDICES`) |
| `POST /companies/<id>/checks/run` | start the checks for the company on a thread of its own; answers at once with `progress` |
| `GET /companies/<id>/checks` | the eight `cards`, the checks the app runs (`registered`), how far the company's latest run got (`progress`, null before one) and every check's `latest_runs` |

Errors are JSON too, `{"error": <word>, "reason": <words or null>}`: 400 `bad_request`, 401
`unauthorized`, 404 `not_found` / `no_such_company` / `no_such_card`, 405 `method_not_allowed`,
409 `checks_running`, 503 `store_preparing` / `store_failed`, 500 `internal`.

### Running the checks

`tipcheckchecks.run_checks` runs every registered check for the company, in card order, one
`check_run` each (`libraries/tipcheckchecks/README.md`). `progress` has one step per check:
`state` (`waiting`, `running`, `done`, `partial`, `cant_run`, `failed`), `doing` while it runs and
`said` when it ends, in words, the `reason` it recorded, and the run it wrote (`run_id`, null when a
run found nothing new, with `added`, `overwritten`, `kept`). The app reads it once a second until
`running` is false.

- **One run at a time** in the sidecar, whichever company: a second start is 409 `checks_running`.
  The other routes keep answering meanwhile.
- **NSE is asked only through nsefilings**, trader-essence's `libraries/nsefilings/src`, given as
  `--nsefilings` or `TIPCHECK_NSEFILINGS`; a packaged app has none yet. Without it a run reads only
  what is already in the data folder, and each check says how many files it could not fetch and why.
  With it, the fetch asks **NSE's public archive only, never its `/api/`**, through nsefilings'
  client and its terms: one request every 1.5 s or more host-wide, not during 08:00-16:30 IST on a
  weekday, and stopped at NSE's first refusal, after which no later check in the run asks NSE.
- Fetched files land beside the store, each answer a `source` row: the results and shareholding
  filings in `raw/nse/results-xbrl/<SYMBOL>/` and `raw/nse/shp-xbrl/<SYMBOL>/`, and risks and news'
  three archive files (NSE's surveillance file, its list of equities and its announcements feed) in
  `raw/nse/reg1-ind/`, `raw/nse/equity-list/` and `raw/nse/announcements/`. The run writes on a
  connection of its own; the read routes stay `query_only`.

### Refreshing prices

The answer says `what` happened — `first_pull`, `topped_up`, `repulled` (with the `reason` in words)
or `nothing_new` — with the series' `first_date`, `last_date` and `bars`, what was added
(`bars_added`, `added_from`, `added_to`), `checked_through`, `volume_differences` and `requests`. The
rule behind it is in `libraries/upstoxday/README.md`.

- **`X-Upstox-Token`** carries Upstox's access token, on these two routes only. It is used for that
  one call and dropped: never logged, stored or put in an answer. An unexpected error here is
  answered by its type alone, because its text could quote the token.
- **It can take a while.** Requests to Upstox are at least 3 seconds apart across all refreshes, and
  each may take 30 to time out. The other routes keep answering meanwhile. The app waits 150 seconds
  for this route alone; a refresh it stopped waiting for still finishes here.
- **Its own errors:** 400 `upstox_token_required`; 404 `no_such_benchmark`; 409 `no_current_isin`, or
  `refresh_running` when that instrument is already being refreshed; and 502 when no bars were
  written, with the series left as it was: `prices_token_refused` (sign in again),
  `prices_rate_limited`, `prices_unavailable`, `prices_absent`, `prices_refused`,
  `prices_malformed`, `prices_short` (the new history was shorter than the stored one),
  `prices_overtaken` (another process refreshed it first) or `prices_store`.

## The store it serves

`--db` is the app's store under Electron's user-data directory; `--seed` is the committed seed pack
shipped with the app. On a first run the file is not there, so it is built from the pack with the
store's own loader (`tipcheckstore.loadseed`) — into `tipcheck.sqlite.preparing` beside it, renamed
into place only once the load finishes, so an interrupted first run never leaves a half-loaded store
behind. A store that exists is opened and migrated forward; one from a newer TipCheck is refused,
which `/health` reports as `failed` with the reason.

After the seed, the evidence pack (`tipcheckstore.evidence`) is checked against its header and
loaded, which records its version and date for the cards' "what this has meant before" lines; a pack
that cannot be is a `reason` on a store that is still `ready`.

An existing store takes the pack only when the pack's version is newer than its own `seed_version`
(`2026-12-v10` is newer than `2026-12-v9`); the same or an older one does nothing. The load is one
transaction, so a failure or a kill leaves the store as it was. After a failure, or when either
version is not of that form, the store is still `ready` on the seed it had, and `reason` in `/health`
and the log says why. Prices, and answers a recompute or the app wrote, are kept. A second sidecar
started on the same store during the load waits 5 seconds for it, then serves the store as it is.

Either load takes seconds to a minute (a newer pack about 5 seconds, 32 on one core shared with three
busy processes), so it runs on its own thread: the ready line and `/health` do not wait for it, and
the data routes answer 503 `store_preparing` until it is done. The app sets no limit on `preparing`;
its limits are on `/health`, which answered within a second even on that shared core.

Every read goes through a `PRAGMA query_only` connection: `save.py` stays the only writer of answers.
A price refresh opens a writing connection of its own, keeps raw answers in `raw/` beside the store
file, and holds no transaction while it waits on Upstox.

## Why the standard library's `http.server`

Nine read-only GET routes and four POSTs, for one local client, over a store that is itself standard
library only. FastAPI and uvicorn would bring a dependency tree to freeze and ship in both packaged
launch modes, for routing and validation this file does in a page. The iris contract is kept as it
was: the ready line, the pre-bound `127.0.0.1:0`, `X-Sidecar-Token` with `hmac.compare_digest`,
`/health` open, `POST /shutdown`.

## Packaged

`packaging/main.py` is the entry a packaged app runs — by its embedded Python, or frozen by
PyInstaller `--onedir`. `incubation/tipcheck/scripts/build-sidecar.sh` stages either one.

```sh
python -m pytest sidecar
```

The suite starts real sidecar processes, one of them building a store from the committed seed pack
and some loading it into an older store (about half a minute); those skip if the pack is not there.
The refresh routes are tested with Upstox mocked, and the checks' run with a stand-in for nsefilings that serves
`libraries/tipcheckxbrl/tests/fixtures` and `libraries/tipcheckrecompute/tests/fixtures`. Nothing makes a network call beyond loopback.
