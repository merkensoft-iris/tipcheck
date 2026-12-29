# TipCheck — the desktop app

The Electron shell over the TipCheck store, with the Python sidecar pattern iris used: Electron's
main process starts a small Python server (`sidecar/`, over `libraries/tipcheckstore` and
`libraries/upstoxday`; see `sidecar/README.md`) and is its only client. This slice has one screen —
pick a company from the seeded store, read its latest stored report with each card's history. No
check runs, no screen that calls the sidecar's Upstox price refresh, and no sign-in yet: Upstox
sign-in is a later slice, and its token will live in main and the OS keychain only.

It sits where trader-essence keeps its desktop apps (Zook is `incubation/zook/`) and uses Zook's
toolchain: electron-vite 5 with a main / preload / renderer split, a plain TypeScript page with no
framework, and a `node:test` suite over a second, test-only `tsc` compile.

```sh
npm install                 # once
npm run dev                 # a checkout: runs the sidecar from the repository (see Launch modes)
npm test                    # typecheck, then the suite: no Electron process, the real sidecar on loopback
```

`TIPCHECK_USER_DATA=.dev-data npm run dev` keeps a development store out of your real user-data
directory; `TIPCHECK_PYTHON=/path/to/python3.12` picks the interpreter.

## How it fits together

```
renderer (sandboxed, contextIsolation)   window.tipcheck: seven IPC calls, no HTTP, no port, no token
   │  ipcRenderer.invoke
main ─ bridge.ts      checks every argument, turns each call into one sidecar request
     ─ SidecarManager  holds the port and this spawn's token; spawn, handshake, health, restarts, stop
   │  http://127.0.0.1:<port>  X-Sidecar-Token
sidecar (Python)      the store's read queries; the store file under user data
```

| Where | What |
|---|---|
| `src/main/index.ts` | Electron wiring only: the window, the IPC handlers (answered only for TipCheck's own window), quitting through the sidecar's clean shutdown |
| `src/main/sidecar/manager.ts` | The SidecarManager. No Electron import: fetch, spawn and timings are injected |
| `src/main/sidecar/launch.ts` | The three launch modes and the sidecar's environment |
| `src/main/sidecar/handshake.ts`, `log.ts` | The ready-line parse; the log file and its replay ring |
| `src/main/bridge.ts`, `paths.ts` | What main answers the renderer; where the store, the log and the seed are |
| `src/preload/index.ts` | `window.tipcheck` |
| `src/renderer/` | The one screen: `app.ts` (mounted by `index.ts`), `format.ts` (how a value or a gap reads) |
| `src/shared/api.ts` | The channels and the shapes that cross the bridge |
| `scripts/build-sidecar.sh`, `electron-builder.yml` | Packaging |

### The data folder

The store is `tipcheck.sqlite` in Electron's `app.getPath('userData')` (or `TIPCHECK_USER_DATA`),
and the sidecar's log is `logs/sidecar.log` beside it. On a first run the file is not there; the
sidecar builds it from the newest seed pack — `seed/` in a checkout, `resources/seed/` in a packaged
app — with the store's own loader, while the screen says the store is being prepared. Nothing is
ever written inside the app bundle: the embedded interpreter runs with `-I -B`, and the sidecar's
environment sets `PYTHONDONTWRITEBYTECODE`.

## The sidecar's lifecycle

| | |
|---|---|
| Token | 32 random bytes, hex, **fresh for every spawn**; passed in `TIPCHECK_SIDECAR_TOKEN`, never on the command line, and redacted from the log |
| Handshake | the sidecar binds `127.0.0.1:0` and prints `{"event":"ready","port":N}`; stdout is reassembled into lines first, so a line split across chunks still counts. No ready line within 30 s is a failed start |
| Health | `/health` until it answers (40 tries, 250 ms apart), then every 10 s with a 5 s timeout. Three failures in a row, or the process exiting by itself, is a crash |
| Restart | kill what is left, then back off 1 s, 2 s, 4 s, 8 s, 16 s; after 5 restarts, status `error` and a **Try again** button with the log behind it. The count resets only after 120 s of running without a failure, so a sidecar that dies every minute still reaches the cap |
| Stop | quitting waits for `POST /shutdown` with the token, then SIGTERM, then SIGKILL, 2 s apart. An exit during stop is not a crash. If main dies without stopping it, the sidecar's stdin closes and it exits by itself |
| Log | every spawn, every line the sidecar printed, every status change and restart, appended to `logs/sidecar.log` (rolled to `.1` past 1 MB) and kept in a ring the screen shows when the sidecar gives up |

Two of iris's behaviours are deliberately not kept: iris reset its restart count on every
successful start (so the 120 s reset never mattered and a crash loop never backed off), and an exit
during its own stop was read as a crash and restarted.

## Launch modes

Tried in this order (`src/main/sidecar/launch.ts`):

| Mode | When | Runs |
|---|---|---|
| **embedded** | packaged, and `resources/sidecar/python/` and `resources/sidecar/app/main.py` are there | the bundled CPython 3.12, `-I -B`, on the sources copied beside `main.py` |
| **pyinstaller** | packaged, and `resources/sidecar/tipcheck-sidecar/tipcheck-sidecar[.exe]` is there | a PyInstaller `--onedir` build (`--onedir` because it starts without unpacking itself, as `--onefile` must) |
| **dev** | not packaged | `TIPCHECK_PYTHON`, else the repository's `.venv/bin/python`, else `python3`, on `bin/tipcheck-sidecar` |

A packaged app with neither sidecar is refused with the paths it looked for; it never falls back to
whatever `python3` the machine has. The sidecar and the store are standard library only, so either
packaged mode stays small — iris dropped its sidecar over torch's size and DLLs, which TipCheck
does not have.

## Packaging

Configured and documented, not run in CI; signing and installers are a later slice.

```sh
TIPCHECK_EMBED_PYTHON=/path/to/cpython-3.12 npm run sidecar:embedded   # or:
TIPCHECK_PYTHON=/path/to/python-with-pyinstaller npm run sidecar:pyinstaller
npm run dist                                                           # electron-builder
```

`scripts/build-sidecar.sh` stages `build/sidecar/`, which `electron-builder.yml` ships as
`resources/sidecar/`, with the seed pack as `resources/seed/`; the app's code is an asar archive.
For the embedded mode, use python-build-standalone's `install/` directory on macOS and Linux and the
embeddable zip on Windows. Build on the platform you are packaging for.

## Tests

`npm test` typechecks, compiles the Electron-free modules to `out/test/`, and runs:

- `manager.test.mjs` — the SidecarManager against a fake sidecar process
  (`tests/fixtures/fake-sidecar.mjs`, scripted per spawn): the handshake (a split ready line too),
  the per-spawn token, a failed start's backoff and its cap, a health failure's restart, the count's
  reset after a healthy spell, a crash loop still reaching the cap, the retry, and the shutdown
  sequence for a sidecar that obeys `/shutdown`, one that only obeys SIGTERM and one that needs
  SIGKILL.
- `sidecar-parts.test.mjs` — the ready-line parse, the launch-mode order, the token's environment,
  the log's redaction and its roll (at start and mid-session), the paths, and the bridge's argument
  checks.
- `screen.test.mjs` — the screen in jsdom, with the page's own `fetch` made to throw, its bridge
  answered by main's handlers through the real manager and the real Python sidecar on a fresh
  user-data directory: the first run builds the store
  from the seed, then a company is picked, its eight cards read against the Phase 1 figures, a
  card's History opened, a held-back value, a missing card and a price card with no judged release
  checked, and the sidecar stopped.

No Electron process is launched, so the suite needs no display and `npm ci` can skip the Electron
binary (`ELECTRON_SKIP_BINARY_DOWNLOAD=1`). The Python sidecar's own contract tests are in
`sidecar/tests/`.
