# tipchecksidecar

The TipCheck sidecar: the store's read queries served to the desktop app over loopback HTTP. A thin
entry over `libraries/tipcheckstore` — it holds no query of its own, never writes an answer and
never reaches the network. The Electron app's main process starts it, owns its lifecycle and is its
only client (`incubation/tipcheck/README.md`).

```sh
TIPCHECK_SIDECAR_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))') \
  bin/tipcheck-sidecar --db data/tipcheck.sqlite --seed seed/2026-12-v1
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
| `GET /companies/<id>/cards/<card>` | one of the eight cards |
| `GET /companies/<id>/latest-runs` | `read.latest_runs`: every check's latest run |
| `GET /companies/<id>/history/<check>` | `read.history`: the check's runs newest first, each with the answers it wrote and any prior answer kept |

Errors are JSON too, `{"error": <word>, "reason": <words or null>}`: 400 `bad_request`, 401
`unauthorized`, 404 `not_found` / `no_such_company` / `no_such_card`, 405 `method_not_allowed`,
503 `store_preparing` / `store_failed`, 500 `internal`.

## The store it serves

`--db` is the app's store under Electron's user-data directory; `--seed` is the committed seed pack
shipped with the app. On a first run the file is not there, so it is built from the pack with the
store's own loader (`tipcheckstore.loadseed`) — into `tipcheck.sqlite.preparing` beside it, renamed
into place only once the load finishes, so an interrupted first run never leaves a half-loaded store
behind. That load takes seconds to a minute, so it runs on its own thread: the ready line and
`/health` do not wait for it, and the data routes answer 503 `store_preparing` until it is done. A
store that exists is opened (and migrated forward) as it is; one from a newer TipCheck is refused,
which `/health` reports as `failed` with the reason.

The routes read through `PRAGMA query_only` connections: `save.py` stays the only writer of answers.

## Why the standard library's `http.server`

Seven read-only GET routes and one POST, for one local client, over a store that is itself standard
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
(about ten seconds); it skips if the pack is not there, and makes no network call beyond loopback.
