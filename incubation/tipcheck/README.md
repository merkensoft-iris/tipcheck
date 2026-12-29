# TipCheck — the desktop app

The Electron shell over the TipCheck store, with the Python sidecar pattern iris used: Electron's
main process starts a small Python server (`sidecar/`, over `libraries/tipcheckstore` and
`libraries/upstoxday`; see `sidecar/README.md`) and is its only client. This slice has one screen —
pick a company from the seeded store, read its latest stored report with each card's history — and
Upstox sign-in, which lives in main and the OS keychain only (see [Upstox sign-in](#upstox-sign-in)).
No check runs yet, and nothing in the app calls the sidecar's Upstox price refresh.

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
renderer (sandboxed, contextIsolation)   window.tipcheck: seven IPC calls, no HTTP, no port, no token;
   │                                     window.tipcheck.upstox: sign-in state and its actions
   │  ipcRenderer.invoke
main ─ bridge.ts      checks every argument, turns each call into one sidecar request
     ─ SidecarManager  holds the port and this spawn's token; spawn, handshake, health, restarts, stop
   │  http://127.0.0.1:<port>  X-Sidecar-Token
sidecar (Python)      the store's read queries and the Upstox price refresh; the store file under user data
```

| Where | What |
|---|---|
| `src/main/index.ts` | Electron wiring only: the window, the IPC handlers (answered only for TipCheck's own window), quitting through the sidecar's clean shutdown |
| `src/main/sidecar/manager.ts` | The SidecarManager. No Electron import: fetch, spawn and timings are injected |
| `src/main/sidecar/launch.ts` | The three launch modes and the sidecar's environment |
| `src/main/sidecar/handshake.ts`, `log.ts` | The ready-line parse; the log file and its replay ring |
| `src/main/upstox/` | Upstox sign-in: `oauth.ts` (the flow's pure parts), `callback.ts` (the loopback redirect), `vault.ts` (the keychain), `session.ts` (the sign-in itself), `handlers.ts` (what the renderer may ask). No Electron import |
| `src/main/bridge.ts`, `paths.ts` | What main answers the renderer; where the store, the log and the seed are |
| `src/preload/index.ts` | `window.tipcheck` |
| `src/renderer/` | The one screen: `app.ts` (mounted by `index.ts`), `signin.ts` (the Upstox indicator and keys panel), `format.ts` (how a value or a gap reads) |
| `src/shared/api.ts` | The channels and the shapes that cross the bridge |
| `scripts/build-sidecar.sh`, `electron-builder.yml` | Packaging |

### The data folder

The store is `tipcheck.sqlite` in Electron's `app.getPath('userData')` (or `TIPCHECK_USER_DATA`),
and the sidecar's log is `logs/sidecar.log` beside it. On a first run the file is not there; the
sidecar builds it from the newest seed pack — `seed/` in a checkout, `resources/seed/` in a packaged
app — with the store's own loader, while the screen says the store is being prepared. A store on an
older seed is brought up to that pack the same way, keeping the prices the user pulled. Nothing is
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

## Upstox sign-in

The user signs in with their own Upstox account, through their own Upstox developer app, with
Upstox's OAuth 2 authorization-code flow in the **system browser** (never an embedded webview):

1. **Keys.** The top-right indicator's **Upstox keys** panel takes the app's API key, API secret and
   redirect URL. Register the redirect URL on the Upstox app exactly as shown; the default is
   `http://127.0.0.1:47615/upstox/callback`, and any `http://127.0.0.1` or `http://localhost` URL with
   a port from 1024 up is accepted, then kept and sent to Upstox exactly as entered. For a
   development run, `TIPCHECK_UPSTOX_CLIENT_ID`, `TIPCHECK_UPSTOX_CLIENT_SECRET` and (optionally)
   `TIPCHECK_UPSTOX_REDIRECT_URI` take their place; a packaged app ignores them.
2. **Sign in.** Main listens on the redirect URL's port, on 127.0.0.1 only and only while a sign-in is
   pending (five minutes at most), and opens Upstox's login dialog in the browser with a fresh
   `state` — 32 random bytes, single use, compared in constant time. Upstox takes no PKCE, so the
   state is the check: a redirect without it is refused and the real one can still arrive.
3. **Confirm.** The redirect's code is exchanged for the token (`POST /v2/login/authorization/token`)
   and the profile is read once (`GET /v2/user/profile`) to confirm whose account it is. Those are the
   only two Upstox calls the app makes; nothing is called at start-up or while showing the state.
4. **Until 03:30 IST.** Upstox ends every token at the next 03:30 IST. From then on the indicator
   says the session ended and asks for a new sign-in; the dead token is deleted. **Sign out**
   deletes it at once; **Remove keys** deletes the keys and signs out.

What is kept where:

| | |
|---|---|
| The app's keys and the token | Main only. Sealed with Electron's `safeStorage`, whose key is in the OS keychain (Keychain, DPAPI, Secret Service or KWallet); only the sealed bytes are on disk, in `credentials/` under user data (0700, files 0600). A Linux desktop with no keyring is refused rather than sealed with safeStorage's fixed fallback password |
| The renderer | Only `UpstoxState`: keys present or not, the redirect URL, signed in or waiting or signed out, the user id and name, the expiry, and errors in words. Never a key, the code or the token. The keys go from the form to main once and never come back |
| The sidecar | Nothing: every `TIPCHECK_UPSTOX_*` variable is dropped from its environment, and none of it is logged |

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
- `upstox.test.mjs` — the sign-in with Upstox faked and the browser played by the test over the
  real loopback listener: the dialog URL, the state (single use, a near miss refused, lapsing), the
  keys' and the redirect URL's checks, the 03:30 IST expiry, the keychain (sealed bytes only, private
  modes, an untrusted keyring refused), the whole flow making exactly the exchange and one profile
  read, a forged redirect, a declined sign-in, a refused exchange, a mismatched profile, a lapse, a
  cancel, a busy port, a restart, the session's end, sign-out, environment keys kept out of the
  sidecar and ignored by a packaged app, every IPC answer and push checked for the keys, the code
  and the token, and the indicator and keys panel in jsdom.
- `screen.test.mjs` — the screen in jsdom, with the page's own `fetch` made to throw, its bridge
  answered by main's handlers through the real manager and the real Python sidecar on a fresh
  user-data directory: the first run builds the store
  from the seed, then a company is picked, its eight cards read against the Phase 1 figures, a
  card's History opened, a held-back value, a missing card and a price card with no judged release
  checked, and the sidecar stopped.

No Electron process is launched, so the suite needs no display and `npm ci` can skip the Electron
binary (`ELECTRON_SKIP_BINARY_DOWNLOAD=1`). The Python sidecar's own contract tests are in
`sidecar/tests/`.
