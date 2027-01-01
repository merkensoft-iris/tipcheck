# Repository Guide

TipCheck: check a stock tip against the company's own filings and its price record before you
invest. An Electron app for an investor holding for a month to a quarter — pick a company, pull its
filings and prices, run the checks, read the report.

Built in this order, checks last: **the store and its seed**, then the screens (here now: the
Electron shell, its Python sidecar, the first screen, Upstox sign-in and "Pull the data"), then day
data (here now: Upstox's in `libraries/upstoxday` and the sidecar's refresh routes, NSE's in
`libraries/nsebhavcopy`, and the average stock made from them in `libraries/tipcheckmarket`), then the recompute of the 550's releases (its first, price-free steps are
here now, with step 5 in `libraries/tipcheckxbrl`), then the checks themselves (here now: the runner,
results quality, how price took past results, shareholding, breakouts, against the market, the
valuation, the balance sheet and risks and news, in `libraries/tipcheckchecks`).

## Layout

| Directory | What lives there |
|---|---|
| `libraries/` | One Python package per directory, each with its own `pyproject.toml`, `README.md`, `src/<package>/` and `tests/`. `tipcheckstore` is the store; `tipcheckseed` is the one-time seed builder; `upstoxday` pulls Upstox day candles; `nsebhavcopy` fetches NSE's daily files into the store; `tipcheckmarket` loads the whole market's files from a folder and works out the average and median stock; `tipcheckrecompute` is the recompute of the 550's releases, one module per step; `tipcheckxbrl` is its step 5, from the results XBRL; `tipcheckchecks` is the checks as the app runs them for one company |
| `bin/` | Command-line entry points. They put the libraries on `sys.path` themselves, so no install step is needed |
| `seed/<version>/` | The committed seed pack: one CSV per table, `MANIFEST.json`, `SHA256SUMS`. Rebuilt by `bin/tipcheck-seed`, never edited by hand |
| `docs/` | `store.md` is the store's rules — read it before changing anything under `libraries/tipcheckstore/` |
| `data/` | **Gitignored and runtime-owned.** `tipcheck.sqlite`, `market.sqlite`, `raw/` (every API answer as served), `exports/`. Nothing under it is ever tracked |

## Conventions

- **Python 3.12, standard library only.** `tipcheckseed` depends on `tipcheckstore` for the pack
  format and on nothing else. Tests are `pytest`, and they run with the network off.
- **Money in rupees, percent as percent, times ISO 8601 with `+05:30`.** The study files this repo
  loads from mix Rs lakh with rupees inside one record; the conversion happens once, at the load.
- **A number that is not there says which kind of not-there it is.** There is a closed status
  vocabulary (`docs/store.md`); nothing reads a gap as 0 or as an empty string.
- **`save.py` is the only writer of answers** — `result`, `measure`, `result_input`,
  `result_superseded` and `check_run`. Do not write them from anywhere else.
- **No credentials anywhere in the repo**, and none in the database or the data folder. The Upstox
  token belongs in the OS keychain.
- **The seed builder never fetches.** Both input trees are given on the command line.

## Running it

```sh
bin/tipcheck-load-seed --db data/tipcheck.sqlite --seed seed/2026-12-v2
bin/tipcheck-seed --staged <staged-tree> --recovered <recovered-tree> --out seed/2026-12-v2
python -m pytest libraries/tipcheckstore libraries/tipcheckseed libraries/upstoxday libraries/nsebhavcopy libraries/tipcheckmarket libraries/tipcheckrecompute libraries/tipcheckxbrl libraries/tipcheckchecks
```

Rebuilding the seed needs the fleet's study output files, which are not in this repository. The
pack's `MANIFEST.json` names every one of them with its sha256, so a rebuild can be checked against
the pack that is committed.

## Where this came from

The store's shape, its re-run rules and the import correction are the design the captain signed off
in `tipcheck-results-db`; `docs/store.md` carries the whole of what a later slice needs, so that
report does not have to be read again. The numbers in the seed are the fleet's own study results —
`results-reaction-18-*`, `breakout-*` and `weighted-selection-*` — imported once, with every
correction recorded in `import_correction`.
