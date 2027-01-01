# TipCheck — the desktop app

The Electron shell over the TipCheck store, with the Python sidecar pattern iris used: Electron's
main process starts a small Python server (`sidecar/`, over `libraries/tipcheckstore`,
`libraries/upstoxday` and `libraries/tipcheckchecks`; see `sidecar/README.md`) and is its only
client. Pick a company from the seeded store (and, if you like, say what you were told), see what is
held for it and pull its day prices from Upstox ([Pull the data](#pull-the-data)), run the checks
([Run the checks](#run-the-checks)), and read its report: the tip against the record, then eight
cards, each with its history. The Upstox sign-in lives in main and the OS keychain
([Upstox sign-in](#upstox-sign-in)). All eight checks run in the app: results quality, shareholding,
the balance sheet and risks and news, which read filings (risks and news also NSE's surveillance file
and announcements feed); the valuation, which reads filings and the prices held; and how price took
past results, breakouts and base, and against the market, which read the prices held the next time
the checks are run. **No live pull has ever been made:** every pull so far was a test's, against a
fake Upstox.

It sits where trader-essence keeps its desktop apps (Zook is `incubation/zook/`) and uses Zook's
toolchain: electron-vite 5 with a main / preload / renderer split, a plain TypeScript page with no
framework, and a `node:test` suite over a second, test-only `tsc` compile.

```sh
npm install                 # once
npm run dev                 # a checkout: runs the sidecar from the repository (see Launch modes)
npm test                    # typecheck, then the suite: no Electron process, the real sidecar on loopback
npm run look                # a made-up company's screen and exported file, light beside dark: prints the page to open
```

`TIPCHECK_USER_DATA=.dev-data npm run dev` keeps a development store out of your real user-data
directory; `TIPCHECK_PYTHON=/path/to/python3.12` picks the interpreter.

## How it fits together

```
renderer (sandboxed, contextIsolation)   window.tipcheck: twelve IPC calls, no HTTP, no port, no token;
   │                                     window.tipcheck.upstox: sign-in state and its actions
   │  ipcRenderer.invoke
main ─ bridge.ts      checks every argument, turns each call into one sidecar request
     ─ pull.ts        takes the Upstox token from the session, for one price refresh
     ─ SidecarManager  holds the port and this spawn's token; spawn, handshake, health, restarts, stop
   │  http://127.0.0.1:<port>  X-Sidecar-Token; X-Upstox-Token on a price refresh alone
sidecar (Python)      the store's read queries and the Upstox price refresh; the store file under user data
```

| Where | What |
|---|---|
| `src/main/index.ts` | Electron wiring only: the window, the IPC handlers (answered only for TipCheck's own window), quitting through the sidecar's clean shutdown |
| `src/main/sidecar/manager.ts` | The SidecarManager. No Electron import: fetch, spawn and timings are injected |
| `src/main/sidecar/launch.ts` | The three launch modes and the sidecar's environment |
| `src/main/sidecar/handshake.ts`, `log.ts` | The ready-line parse; the log file and its replay ring |
| `src/main/upstox/` | Upstox sign-in: `oauth.ts` (the flow's pure parts), `callback.ts` (the loopback redirect), `vault.ts` (the keychain), `session.ts` (the sign-in itself), `handlers.ts` (what the renderer may ask). No Electron import |
| `src/main/pull.ts` | The price pull: the one place the sign-in meets the sidecar |
| `src/main/export.ts` | "Export a check": writes the file the page made, only where the save dialog said |
| `src/main/theme.ts` | The window's background, in the computer's light or dark setting |
| `src/main/bridge.ts`, `paths.ts` | What main answers the renderer; where the store, the log and the seed are |
| `src/preload/index.ts` | `window.tipcheck` |
| `src/renderer/` | The page: `app.ts` (mounted by `index.ts`: the search, the tip and the report), `checks.ts` ("Run the checks"), `pull.ts` ("Pull the data"), `gaps.ts` (what is missing, in words), `reaction.ts` and `market.ts` (the words of cards 2 and 5), `breakouts.ts` (card 4's words and chart), `signin.ts` (the Upstox indicator and keys panel), `export.ts` (the exported file), `format.ts` (how a value or a status reads) |
| `src/shared/api.ts` | The channels and the shapes that cross the bridge |
| `src/shared/palette.ts` | Every colour in the app, each with a light and a dark value |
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
| Log | every spawn, every line the sidecar printed, every status change and restart, appended to `logs/sidecar.log` (rolled to `.1` past 1 MB) and kept in a ring the screen shows when the sidecar gives up, and under **Show log**. The sidecar's token and the Upstox token are both redacted, earlier ones included; lines are put together before they are logged, so a token split across two chunks of output is still found |
| Requests | GETs, 30 s each. A price refresh, of a company or a benchmark, is the one POST but the checks' start, the one request with `X-Upstox-Token`, and has a limit of its own: 150 s, from the most the library does (the sum is beside `refreshTimeoutMs` in `manager.ts`) |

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
   only two Upstox calls main makes; nothing is called at start-up or while showing the state. The
   sidecar asks Upstox for day candles, and only when the user presses the button (below).
4. **Until 03:30 IST.** Upstox ends every token at the next 03:30 IST. From then on the indicator
   says the session ended and asks for a new sign-in; the dead token is deleted. **Sign out**
   deletes it at once; **Remove keys** deletes the keys and signs out.

What is kept where:

| | |
|---|---|
| The app's keys and the token | Main only. Sealed with Electron's `safeStorage`, whose key is in the OS keychain (Keychain, DPAPI, Secret Service or KWallet); only the sealed bytes are on disk, in `credentials/` under user data (0700, files 0600). A Linux desktop with no keyring is refused rather than sealed with safeStorage's fixed fallback password |
| The renderer | Only `UpstoxState`: keys present or not, the redirect URL, signed in or waiting or signed out, the user id and name, the expiry, and errors in words. Never a key, the code or the token. The keys go from the form to main once and never come back |
| The sidecar | The token alone, in the `X-Upstox-Token` header of each price refresh; it uses it for that call and drops it. Never the keys: every `TIPCHECK_UPSTOX_*` variable is dropped from its environment, and none of it is logged |

## Pull the data

![Pull the data, with a made-up company](docs/pull-the-data.png)

One row per kind of data for the chosen company, counted from the store (`GET /companies/<id>/held`):
how many, from when to when, when last fetched and what is missing. Only day prices can be pulled, so
only their row has a button. The other rows came with the seed, or are not pulled or run by the app
yet, and say so; there is no overall count or progress bar.

**A pull.** The renderer names a company. Main checks the id, reads the token from the session at that
moment (`UpstoxSession.tokenForRefresh`, null when signed out or past 03:30 IST) and posts to the
sidecar, which asks Upstox. The answer says in words what happened (a first pull, a top-up, the whole
history again and why, or nothing new) or what went wrong and what to do next; each error has its own
words in `pull.ts`. The row and the report are then read again. The report's answers are still the
stored ones until the checks are run, and the page says so. One press brings up to three, one after another: the
company's own prices, then NIFTYBEES's (the fund that stands for the Nifty 50), then its sector index's. The
sidecar says which (`held`'s `pulls`), and the row says so before the press; a company with no sector index
pulls two and says why. Each has its own limit and its own line in the outcome.

| While it runs | |
|---|---|
| What is shown | what it is doing and for how long so far; no percentage, because none is known |
| A second click | nothing: one pull at a time in the app, and the sidecar refuses a second for the same company (`refresh_running`) |
| One of the three fails | nothing after it is asked for. What came before it stays, and the row says which came, which failed and why, and which was not asked for |
| One already complete | Upstox is not asked for it, so the next company does not fetch the fund again |
| Another company | can be opened; on coming back the row shows the pull still running, or how it ended |
| The 150 s pass | the page stops waiting and says the pull may still finish; pulling again later adds what is missing or says there is nothing new |
| The sidecar stops | the pull ends in words; a pull is written whole or not at all. The button returns when the store is ready again |
| Quitting | the sidecar is stopped as always, without waiting for Upstox; the prices held stay as they were |

### What is missing, and the states not shown

A gap is named where it appears, from a fact in the store or in the app. Shown today:

| State | Where, and the fact behind it |
|---|---|
| Signed out, or the session ended | top bar and the prices row: the session, and the last day held |
| No prices yet; no current ISIN | the prices row |
| Upstox not answering, or refusing | the prices row, in amber: the last `source` row for the company's instrument, so it is still said after a restart |
| Results with no prices | the prices row and card 2: answers stored as `before_price_history` |
| A bank | cards 6 and 7: the latest results filing's own form is the banking one |
| Too few results | cards 2, 4 and 5: under five counted |
| The sessions after a result are not in yet | cards 2 and 5: answers stored as `too_recent`, with their reason |
| A filing with only half-year figures | card 1: the filing is stored as 6 months, with the quarter's figures `not_in_filing`. Profit and revenue are shown worked out from the quarter before, labelled so, where it is on file; the quarter is not judged |
| Failed a data check | card 6: figures stored as `held_back`, with their reason |
| No news archive | the news row and card 8: the dates the stored news check covers, or that there is none. A release before 22 Sep 2026 is stored `unavailable`, with its window's start |
| No market file | cards 2 and 5, the average and the median stock: NSE's whole-market files are not loaded on this computer, or end before the window does; for card 2, also a file made before the one-session average |
| A result not judged | card 2: it was flat, or results quality did not judge it, with why; its move is shown |
| No sector index | cards 2 and 5, its sector: the store has none for the company, or none of NSE's indices is of that whole sector |
| Nothing held, or listed with no file | the filings, actions and news rows, and the cards that read them |

Not shown, because nothing can detect it yet:

- **NSE not answering, outside a run of the checks.** The pull screen's filings rows still say only
  what the store holds; a run's own row says what NSE answered (below).

## Run the checks

One row per card, in the report's order (`GET /companies/<id>/checks`). A check the app runs has a
**Run the checks** button under the rows; one it did not run would say the app does not run it yet and
show the latest stored run, so its card would be the studies' answer. Today all eight run
(`libraries/tipcheckchecks/README.md`): how price took past results, breakouts and base, and against
the market, which read the prices held and fetch nothing, and results quality, shareholding, the
valuation, the balance sheet and risks and news. Results quality fetches the company's results filings since 2017 that the store lists
and this computer lacks, from NSE's public archive through nsefilings, then reads step 1 and step 5
for every quarter since 2018; the balance sheet reads step 5's balance sheet for every release since
2018 from the same files, which a run fetches once; shareholding fetches its shareholding filings the
same way, reads each file and runs step 6 for every quarter end since 2018; the valuation reads
step 5's valuation for every release since 2018 from the results files, priced on the last close held
before each release and the shareholding filing's share count. It asks Upstox for nothing: new prices
come from "Pull the data".
Risks and news reads the pledges in the store's
shareholding filings and fetches NSE's surveillance file and announcements feed from the same archive,
then reads each release's news window since 2018; card 8 leads with a bad item before the latest
results, then a pledge of 10% or more, then a surveillance stage, then a smaller pledge, and lists the
pledge and the surveillance reading with their dates. Its "what this has meant before" follows the
same order: the bad-item line, the study's 25%+ or 10-25% pledge band, and for a surveillance stage or
a pledge below 10% the plain fact that no study measured it. A news window is always named by its
quarter ("before the Jul–Sep 2026 results"), and only the newest results release's window in the store
counts as the latest: when that one is not answered, the card says its news is not available and names
the older window's finding by its quarter, with no bad-item line. The card's first line never reads as
all clear over a part it did not read: a pledge or surveillance reading that is missing is named
("Not read: NSE's surveillance list."), and the line is shown as missing data.

They fetch only the filings the store already lists — the seed's harvest, up to the Jul–Sep 2026
quarter. A company with none listed since 2018 cannot be run, and later quarters are not
fetched: finding a company's filings on NSE (its `/api/` listing) is a later piece, not built now.

While it runs, its row says what it is doing, in words (which step, how many files fetched of how
many); the page reads that once a second and reads the report again when the run ends. It then says
how it ended — done, partial or could not run — with the reason, what it wrote (added, overwritten,
kept in the history) or that there was nothing new. There is no overall result and no count of
checks passed.

| Missing state | Where, and the fact behind it |
|---|---|
| NSE refused | the row, in amber: the fetch stopped at the first refusal, and how many were fetched before it |
| NSE not asked now | the row: 08:00-16:30 IST on a weekday, nsefilings' and this host's quiet hours |
| No fetcher here | the row: nsefilings is not set up (`TIPCHECK_NSEFILINGS`), so only files already here are read |
| Files that did not come | the row and the card's run line: how many releases or quarters were not read, and each reason with its count |
| Nothing to read | the row, could not run: no filing of the kind the check reads (results, or shareholding) since 2018 is listed for the company in this store |
| A quarter with no quarterly figure | card 1: written with why, and not judged |
| A bank, an NBFC or an insurer | card 7: each release written with every figure not applicable, and why; the row says so |
| No prices for the company or the Nifty, or a split since they were pulled | the run lines and rows of cards 2 and 5, could not run; the stored answers stay |
| No prices for the company | card 6's run line and row, could not run: sign in to Upstox and pull its prices; nothing is fetched, and the stored answers stay |
| A release the prices held cannot price | card 6's run line and row, partial: released before the first close held, or after the last pull; or its share count fails its check against a later filing (a split missing from the store) |
| Part of the market missing | the rows of cards 2 and 5, partial: no market file, no prices for the sector index, or releases that keep the studies' answer |
| No prices, or a split since they were pulled | card 4 and its row, could not run: what to pull, and the day it stood at before |
| Too few prices, or too little traded | card 4: where it stands is not read, and why; a thinly traded stock gets no line from the studies |
| News not covered | card 8's run line: how many releases since 22 Sep 2026 have a window the announcements feed copies held do not cover; NSE's feed holds only its latest announcements, so those stay as they were |
| No day prices for a window | card 8's run line: how many releases since 22 Sep 2026 found nothing flagged but have no day prices held to count their window's sessions; a weekday count could miss a day, so those stay as they were |

The app's answers are `origin = app`, version `1.0.0`; the study's answer each one replaced is kept in
the card's History.

## The report: the tip, and the card anatomy

**The tip is optional** (Phase 1 call 2): under the search, "What were you told?" takes any of six
claims, who said it and their words. When anything is given, the report opens with "Your tip, against
the record": each ticked claim answered with the finding of the card that checks it, marked where the
app has not run that card for this company, saying whether an answer is stored and whether the app
runs that check at all yet. It is kept in this window only and sent nowhere,
unless you export the check: saving a check is not built yet.

**Every card has the same parts** (call 1): one plain finding, the facts behind it, **what this has
meant before** — the evidence pack's line for that finding, with the number of cases behind it, the
pack's version and the date it was measured (call 7; `docs/store.md`, "The evidence pack") — and a
count of what the card rests on. Results quality picks its line by what it found and says why none
applies where the studies measured nothing like it; the balance sheet shows the line for its finding,
borrowings over equity, and says why none applies where that is not known (a bank, say); the valuation
shows the trailing P/E's line, and says why none applies where the latest release has no P/E (a loss
over the year, say); shareholding picks its line by the latest quarter's pledge; risks and news picks
its line by what it found and says where no study measured it. No card, and nothing above them, adds
up to a verdict.

**How price took past results** (`src/renderer/reaction.ts`) says how many of the results judged the price
followed, ignored and went against, then shows the latest result with a move: the stock on its reaction
session, beside the Nifty, its sector, the average stock and the median stock over the same days. Its line from the
studies is the one for what the sector did that day, where one fits.

**Breakouts and base** (`src/renderer/breakouts.ts`) says where the stock stood at its last stored
close and draws it: the closes, the base's top dashed and its bottom dotted, the breakout a ring and
the close that fell back a cross, each labelled, so nothing rests on colour. Beside it stands the
studies' finding that buying breakouts had no edge. It is a state, not a signal.

**Against the market** (`src/renderer/market.ts`) shows the latest result followed for a full month: the
stock, then the Nifty, its sector, the average stock and the median stock over the same days, and how
often it beat each since 2018. Under them one line counts the stocks averaged and left out.

## Light and dark

The app follows the computer's setting; there is no switch inside it. Every colour is one of the names
in `src/shared/palette.ts`, and is written nowhere else: the build puts them into `index.html`, the
window's own background and the sign-in page read them, and so does an exported check. The base is
Zook's palette; the fill behind a notice in dark, which Zook has none of, is a sister app's.

## Export a check

What a company's report shows is already kept on this computer: its stored answers open again after a
restart, signed in or not. **Export this check**, at the top of the report, writes the report on the
screen as one HTML file, where the system's save dialog says. It opens in any browser with no network,
no script and no other file, follows light and dark, and prints on white.

| | |
|---|---|
| In it | the eight cards as drawn, with the chart, every gap and what such findings have meant before; each answer's version, when it was worked out and the date its data ends; where the data came from; the day the copy was made; that it is not advice; and, if you gave a tip, the claims ticked and the words typed |
| Left out | who gave the tip, each card's History, and any path on the computer that a stored reason quotes. The page never has a token, a key or the log's lines to put in; main takes out any token it knows all the same |
| How | `export.ts` copies the cards the page has drawn, under the page's own sheet, so the two cannot drift. `main/export.ts` writes it and tells the page only whether it was saved, or why not in words |

An exported file cannot be opened in TipCheck again.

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
- `pull.test.mjs` — "Pull the data" end to end over a small made-up store: every outcome and every
  error in words, a second click, leaving and coming back, the limit passing and the retry, the
  sidecar killed mid-pull, quitting mid-pull, the fund and the sector index after the company, one refused
  and the one after it not asked; then every answer, pushed state, log line, the page and
  every file under user data searched for the token.
- `upstox.test.mjs` — the sign-in with Upstox faked and the browser played by the test over the
  real loopback listener: the dialog URL, the state (single use, a near miss refused, lapsing), the
  keys' and the redirect URL's checks, the 03:30 IST expiry, the keychain (sealed bytes only, private
  modes, an untrusted keyring refused), the whole flow making exactly the exchange and one profile
  read, a forged redirect, a declined sign-in, a refused exchange, a mismatched profile, a lapse, a
  cancel, a busy port, a restart, the session's end, sign-out, environment keys kept out of the
  sidecar and ignored by a packaged app, every IPC answer and push checked for the keys, the code
  and the token, and the indicator and keys panel in jsdom.
- `checks.test.mjs` — over the same real sidecar, whose checks ask a stand-in for nsefilings that
  serves the step-5 fixture filings: every card's anatomy and its meant-before line with its sample
  size, the tip given and cleared, "Run the checks" started, followed and ended partial with its
  reasons, every URL it asked under NSE's public archive (never its `/api/`), the card then showing
  the app's run, and a second start turned away; and cards 2 and 5 over made-up prices and a made-up
  market file (`tests/fixtures/made_up_market.py`).
- `reaction.test.mjs`, `market.test.mjs` — the sentences, facts, counts and gaps of cards 2 and 5 on made-up cards.
- `breakouts.test.mjs` — card 4's sentence, facts and gaps for every state, and its chart's marks and
  labels, on made-up cards; `checks.test.mjs` runs the check itself over made-up prices.
- `palette.test.mjs` — no colour outside the palette, the contrast of every text-on-background pair the styles use (4.5 to 1,
  both modes), and the window and the sign-in page following the setting.
- `export.test.mjs` — the exported file on a made-up company: the cards as the screen draws them, nothing outside the file,
  hostile names and tip words as text, paths and who gave the tip left out; and main's end: cancelled, failed, refused.
- `kept.test.mjs` — a run's answers open again after the sidecar and the window are started afresh with nobody signed in,
  and export from there.
- `screen.test.mjs` — the screen in jsdom, with the page's own `fetch` made to throw, its bridge
  answered by main's handlers through the real manager and the real Python sidecar on a fresh
  user-data directory: the first run builds the store
  from the seed, then a company is picked, its eight cards read against the Phase 1 figures, a
  card's History opened, a held-back value, a missing card and a price card with no judged release
  checked, the pull screen's rows and the missing states read against the seed, and the sidecar
  stopped.

The tests that run the real sidecar start it from `tests/fixtures/sidecar_fake_upstox.py`, never
from the shipped entry: that process refuses to look up or connect to anything but 127.0.0.1, and its
refresh asks a fake Upstox. The shipped sidecar has no switch for this.

No Electron process is launched, so the suite needs no display and `npm ci` can skip the Electron
binary (`ELECTRON_SKIP_BINARY_DOWNLOAD=1`). The Python sidecar's own contract tests are in
`sidecar/tests/`.
