# TipCheck

TipCheck: check a stock tip against the company's own filings and its price record before you invest.

Your broker says a company is a good investment. TipCheck pulls that company's own quarterly
filings, its shareholding filings and its price record, runs the checks the fleet's studies
already validated, and reports what they say — so the tip is checked against the record rather
than taken on trust.

## What is here now

The **results store** and its **seed**: the database every later slice reads and writes, and the
one-time load of what the studies have already found. And the **desktop app's shell**: an Electron
app whose main process runs the store's read queries in a Python sidecar: pick a company, see what
is held for it and **pull its day prices** from Upstox, read its latest stored report and each card's
history. **Upstox sign-in** is run by the app's main process with the token in the OS keychain. And
the first steps of the **recompute** of the 550's releases: results direction from the studies'
`financials.csv`, and the shareholding check's pledge measures, rebuilt from the filings already in
the store, both written through the store's save routine; and step 5, quality, balance sheet,
shares and valuation read from the results XBRL files, fetched from NSE through `nsefilings` (built
and tested on fixture files; the full fetch has not been run). And the first of the **checks**:
the runner every check plugs into, and results quality, shareholding, the balance sheet and risks
and news, run from the app for the company picked, which fetch only the results and shareholding
filings the store already lists (risks and news also reads NSE's public surveillance file and
announcements feed); the valuation, which reads the same results filings and prices each release on
the day prices held; and how price took past results, breakouts and base, and against the market,
which read the day prices held and fetch nothing (see `libraries/tipcheckchecks/README.md`). One pull in
the app brings the company's prices, then NIFTYBEES's (the Nifty 50 fund) and its sector index's. No
live pull has been made yet; the tests use a fake Upstox. `bin/tipcheck-bhavcopy`, run by hand,
fetches NSE's daily price files, and `bin/tipcheck-market` loads a folder of them already held, back
to 2018, and works out the average and the median stock bought on any day, which cards 2 and 5 read
when they are there.
See `docs/store.md` for the store's rules and [Layout](#layout) for where everything lives.

| Package | What it is |
|---|---|
| `libraries/tipcheckstore/` | The store: the schema and its migrations, the save routine and run log (the only writer of answers), the card read queries, and the first-start seed loader |
| `libraries/tipcheckseed/` | The one-time seed builder: reads the studies' own output files from a path given on the command line, never fetches, and writes the committed `seed/<version>/` pack |
| `libraries/upstoxday/` | Upstox day candles for a company, the Nifty or a sector index: the top-up and re-pull rule, kept as `price_series` and `price_bar` rows |
| `libraries/nsebhavcopy/` | NSE's daily bhavcopy files: one per session, kept raw and parsed into the store's day bars |
| `libraries/tipcheckmarket/` | The average and the median stock bought on any day, from a folder of NSE's daily files, with splits and bonuses from NSE's own list; kept in `market.sqlite`, apart from the store |
| `libraries/tipcheckrecompute/` | The recompute of the 550 companies' releases, one module per step, writing through the store's save routine; so far step 1 (results direction from `financials.csv`, read from a path given on the command line, never fetched) and the pledge step. Its `README.md` names every difference from the study's own answers |
| `libraries/tipcheckxbrl/` | Step 5 of the recompute: fetches the results XBRL files the store lists, reads them with v4's method, and saves the answers as `recomputed` (`bin/tipcheck-xbrl`; see its `README.md`) |
| `libraries/tipcheckchecks/` | The checks as the app runs them for one company: the runner (one `check_run` per check, the progress the screen reads), what a stock is measured against, and, so far, results quality, how price took past results, shareholding, breakouts, against the market, the valuation, the balance sheet and risks and news (see its `README.md`) |
| `sidecar/` | The sidecar: the store's read queries, the Upstox price refresh and the run of the checks, over loopback HTTP, behind a per-launch token, for the app's main process only |
| `incubation/tipcheck/` | The desktop app: Electron main, preload and renderer; the SidecarManager and its three launch modes; packaging |

## Layout

| Directory | What lives there |
|---|---|
| `libraries/` | One Python package per directory, each with its own `pyproject.toml`, `README.md`, `src/<package>/` and `tests/` |
| `sidecar/` | The thin Python entry the app runs over `libraries/`, laid out the same way |
| `incubation/tipcheck/` | The Electron app, with its own `package.json` and `npm test` |
| `bin/` | Command-line entry points |
| `seed/<version>/` | The committed seed pack: one CSV per table, `MANIFEST.json` and `SHA256SUMS` |
| `docs/` | The rules later slices build on |
| `data/` | **Gitignored.** The runtime data folder: `tipcheck.sqlite`, `market.sqlite`, `raw/`, `exports/` |

## Running it

Everything is Python 3.12, standard library only.

```sh
# Load the committed seed into a fresh database
bin/tipcheck-load-seed --db data/tipcheck.sqlite --seed seed/2026-12-v2

# Rebuild the seed pack from the studies' own files (needs those files; never fetches)
bin/tipcheck-seed --staged <staged-dir> --recovered <recovered-dir> --out seed/2026-12-v2

# Load a folder of NSE's whole-market daily files and work out the average stock (never fetches)
bin/tipcheck-market <folder> --data data

# Recompute the shareholding check's pledge measures from the store (no network)
bin/tipcheck-recompute-pledges --db data/tipcheck.sqlite

# Recompute results direction into the store (needs the seeded store and the studies' financials.csv)
bin/tipcheck-recompute-results-direction --db data/tipcheck.sqlite \
  --financials <recovered-dir>/breakout-550/financials.csv --report data/recompute-t6-report.json
```

```sh
# The app, from a checkout (Node 22; the sidecar runs on this checkout's Python 3.12)
cd incubation/tipcheck && npm install && npm run dev
```

```sh
# Tests (no network beyond loopback; Upstox is mocked completely)
python -m pytest libraries/tipcheckstore libraries/tipcheckseed libraries/upstoxday libraries/nsebhavcopy libraries/tipcheckmarket libraries/tipcheckrecompute libraries/tipcheckxbrl libraries/tipcheckchecks
python -m pytest sidecar
(cd incubation/tipcheck && npm test)
```
