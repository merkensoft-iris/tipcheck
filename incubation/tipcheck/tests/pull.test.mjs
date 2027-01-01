// "Pull the data", end to end without Electron and without Upstox: the screen in jsdom, main's
// handlers, the real UpstoxSession over a fake keychain, the real SidecarManager and the real Python
// sidecar - started from the test-only entry (fixtures/sidecar_fake_upstox.py), whose process cannot
// reach past loopback and whose refresh asks a fake Upstox steered from here. The companies and the
// prices are made up. One token is used throughout, and at the end everything that was answered,
// pushed, logged, drawn or kept on disk is searched for it.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { JSDOM } from "jsdom";
import { fakeSeal, load, PYTHON, ROOT, tempDir, waitFor, withFakeUpstox } from "./helpers.mjs";

const { SidecarManager, DEFAULT_TIMING } = await load("src/main/sidecar/manager.js");
const { SidecarLog } = await load("src/main/sidecar/log.js");
const { resolveLaunch, sidecarEnv } = await load("src/main/sidecar/launch.js");
const { makeHandlers } = await load("src/main/bridge.js");
const { makePullHandler } = await load("src/main/pull.js");
const { appPaths } = await load("src/main/paths.js");
const { Vault } = await load("src/main/upstox/vault.js");
const { UpstoxSession } = await load("src/main/upstox/session.js");
const { mountApp } = await load("src/renderer/app.js");
const { benchmarkWords, failureWords, outcomeWords, when } = await load("src/renderer/pull.js");

const TOKEN = "FAKE-UPSTOX.recognisable-secret.0123456789";
const T0 = Date.parse("2026-12-24T15:31:00Z"); // 21:01 IST
const [MADEUPCO, BLANKCO, NOISINCO, , SOFTCO] = [1, 2, 3, 4, 5];

const userData = tempDir("pull-userdata");
const steer = tempDir("pull-upstox"); // beside the user data, never in it
const paths = appPaths({ userData, packaged: false, resourcesPath: "/nowhere", appPath: ROOT });
const listeners = { app: [], upstox: [] };
const seen = []; // every answer and every pushed state the renderer was given
const now = { t: T0 };
let manager;
let session;
let pullPrices;
let handlers;
let dom;
let app;

const plan = (over = {}) =>
  writeFileSync(join(steer, "plan.json"), JSON.stringify({ token_sha256: createHash("sha256").update(TOKEN).digest("hex"), at: "2026-12-24T21:01:00+05:30", last: "2026-12-24", ...over }));
const hold = () => writeFileSync(join(steer, "hold"), "");
const release = () => rmSync(join(steer, "hold"), { force: true });
const asked = () => (existsSync(join(steer, "asked.jsonl")) ? readFileSync(join(steer, "asked.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l)) : []);

/** A session as a finished sign-in leaves it in the keychain. */
function signIn(accessToken = TOKEN, expiresAt = Date.parse("2026-12-25T03:30:00+05:30")) {
  const vault = new Vault(paths.credentials, fakeSeal(), "darwin");
  vault.write("upstox-session", JSON.stringify({ accessToken, userId: "AB1234", userName: "Made Up", issuedAt: T0, expiresAt }));
  void session?.dispose();
  session = new UpstoxSession({
    vault,
    fetch: async () => {
      throw new Error("the sign-in is not used here");
    },
    openExternal: async () => {},
    packaged: true,
    env: {},
    now: () => now.t,
    onChange: pushUpstox,
  });
  pushUpstox(session.state());
}
function pushUpstox(state) {
  seen.push(state);
  listeners.upstox.forEach((fn) => fn(state));
}

const tell = async (answer) => {
  const said = await answer;
  seen.push(said);
  return said;
};

before(async () => {
  plan();
  manager = new SidecarManager({
    fetch,
    timing: { initialBackoffMs: 50, healthIntervalMs: 200 },
    log: new SidecarLog(paths.log),
    onChange: (s) => {
      seen.push(s);
      listeners.app.forEach((fn) => fn(s));
    },
    spawnSpec: (token) => {
      const launch = withFakeUpstox(
        resolveLaunch(
          { packaged: false, resourcesPath: "/nowhere", repoRoot: paths.repoRoot, platform: process.platform, env: { TIPCHECK_PYTHON: PYTHON }, exists: existsSync },
          { db: paths.db, seed: join(userData, "no-seed") },
        ),
      );
      const env = sidecarEnv(process.env, token);
      assert.ok(!JSON.stringify([env, launch.args]).includes(TOKEN));
      return { command: launch.command, args: launch.args, cwd: launch.cwd, env: { ...env, FAKE_UPSTOX_DIR: steer, FAKE_UPSTOX_MADE_UP: "1" } };
    },
  });
  signIn();
  handlers = makeHandlers(manager);
  pullPrices = makePullHandler(manager, { tokenForRefresh: () => session.tokenForRefresh(), state: () => session.state() });
  const bridge = {
    state: async () => handlers.state(),
    onState: (fn) => listeners.app.push(fn),
    findCompanies: (text) => tell(handlers.findCompanies(text)),
    report: (id) => tell(handlers.report(id)),
    history: (id, check) => tell(handlers.history(id, check)),
    held: (id) => tell(handlers.held(id)),
    checks: (id) => tell(handlers.checks(id)),
    runChecks: (id) => tell(handlers.runChecks(id)),
    pullPrices: (id) => tell(pullPrices(id)),
    restartSidecar: () => handlers.restart(),
    logs: async () => manager.opts.log.lines(),
    upstox: { state: async () => session.state(), onState: (fn) => listeners.upstox.push(fn) },
  };
  dom = new JSDOM(readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8"));
  dom.window.fetch = () => {
    throw new Error("the renderer must not fetch");
  };
  app = mountApp(dom.window.document, bridge);
  await manager.start();
  await waitFor(() => manager.state().store?.state === "ready", 30_000, "the store");
  await app.idle();
});

after(async () => {
  release();
  await session?.dispose();
  await manager?.stop();
});

const $ = (sel) => dom.window.document.querySelector(sel);
const $$ = (sel) => [...dom.window.document.querySelectorAll(sel)];
const row = () => $(`#pull .stp[data-kind="prices"]`);
const button = () => row().querySelector("button");
const beside = () => [...row().querySelectorAll(".with")].map((line) => line.textContent);
const outcome = () => row().querySelector(".outcome")?.textContent ?? null;

async function pick(name) {
  const input = $("#search");
  input.value = name;
  input.dispatchEvent(new dom.window.Event("input"));
  await waitFor(() => $$("button.pick").some((b) => b.querySelector(".sym").textContent === name), 5000, name);
  $$("button.pick").find((b) => b.querySelector(".sym").textContent === name).click();
  await waitFor(() => $("#pull h2")?.textContent === name && !$("#pull").hidden, 5000, `${name}'s rows`);
  await app.idle();
}

/** Click, wait for the pull to end, and give back what the screen says happened. */
async function pullAndRead() {
  assert.equal(button().disabled, false, "there is something to click");
  button().click();
  await waitFor(() => outcome() !== null && !row().querySelector(".elapsed"), 10_000, "the end of the pull");
  await app.idle();
  return outcome();
}

test("before any pull: the row names the gap, and what cannot be pulled says so", async () => {
  await pick("MADEUPCO");
  assert.match(row().textContent, /No price history for this company yet: pull it\./);
  assert.match(row().textContent, /3 older results can't be followed up: the price history the study used starts 1 February 2026\./);
  assert.equal(button().textContent, "Pull prices");
  assert.ok(row().classList.contains("amber"));
  assert.equal($("#data-to").textContent, "No prices yet");
  assert.equal($$("#pull .stp button").length, 1);
  assert.match(row().textContent, /Pull prices fetches, one after another: this company's day prices, NIFTYBEES \(the Nifty 50 fund\)\. One that is already complete is not asked for again/);
  assert.match(row().textContent, /No sector index is fetched: no NSE index of its whole sector, Made-up goods, is followed here\./);
  assert.match($(`#pull .stp[data-kind="results"]`).textContent, /7 results filings held.*1 of them was listed with no file to read/);
});

test("a running pull says what it is doing; a second click asks nothing; another company can be looked at", async () => {
  hold();
  const before = asked().length;
  button().click();
  const old = button();
  await waitFor(() => asked().length === before + 1, 5000, "the request");
  assert.match(row().textContent, /Downloading day candles from Upstox, one request at a time: this company and NIFTYBEES \(the Nifty 50 fund\), in that order….*so far/);
  assert.match(row().textContent, /This can take some minutes: at most 6 requests/);
  assert.doesNotMatch(row().textContent, /%/);
  assert.ok(button().disabled);
  button().click();
  old.click();

  await pick("BLANKCO");
  assert.ok(button().disabled, "one pull at a time");
  assert.match(row().textContent, /MADEUPCO's prices are being pulled/);
  assert.equal(outcome(), null);
  await pick("MADEUPCO");
  assert.ok(row().querySelector(".elapsed"), "still running on coming back");
  await pick("BLANKCO");
  release();
  await waitFor(() => !button().disabled, 5000, "the pull to end while away");
  assert.equal(outcome(), null, "its outcome is not shown on another company");
  await pick("MADEUPCO");
  assert.match(outcome(), /^First pull: \d+ days, 1 Jan 2026 to 24 Dec 2026\.$/);
  assert.match(beside()[0], /^NIFTYBEES \(the Nifty 50 fund\): First pull: \d+ days, 1 Jan 2026 to 24 Dec 2026\.$/);
  // Once each: a decade a request, two for the company and two for the fund, and none from a second click.
  assert.equal(asked().length - before, 4);
  assert.ok(asked().every((a) => a.expected_token), "Upstox got the token of the sign-in");
});

test("after a pull the row and the report have refreshed themselves, and the answers have not changed", async () => {
  assert.match(row().textContent, /\d+ days of prices held, 1 Jan 2026 to 24 Dec 2026\. Last fetched 24 Dec 2026, 21:01 IST\./);
  assert.match(row().textContent, /Complete to 24 Dec 2026\. A day's price is final only from 20:00 IST/);
  assert.equal($("#data-to").textContent, "Prices to 24 Dec 2026");
  assert.match($("header.company").textContent, /Prices are held to 24 Dec 2026\. No answer below was computed from them\./);
  assert.match($("#pull .banner").textContent, /do not change the report below/);
  assert.match($("#pull .pull-foot").textContent, /raw\/upstox\/day\/NSE_EQ_INE000A01027\//);
  assert.ok(existsSync(join(userData, "raw", "upstox", "day", "NSE_EQ_INE000A01027")));
});

test("nothing new, a top-up and a re-pull are each said in plain words, and an open History stays open", async () => {
  assert.equal(await pullAndRead(), "Nothing new: prices were already complete to 24 Dec 2026.");
  const history = () => $(`section.card[data-card="price_reaction"] details.history`);
  history().open = true;
  plan({ at: "2026-12-29T21:00:00+05:30", last: "2026-12-29" });
  assert.equal(await pullAndRead(), "Topped up with 3 days, to 29 Dec 2026.");
  assert.ok(history().open);
  assert.match(row().textContent, /1 Jan 2026 to 29 Dec 2026/);
  plan({ at: "2026-12-30T21:00:00+05:30", last: "2026-12-30", scale: 0.5 });
  assert.match(await pullAndRead(), /^The whole history was pulled again: \d+ days, 1 Jan 2026 to 30 Dec 2026\. Why: Upstox's prices for 10 of the last 10 stored sessions have changed \(close on \d+ Dec 2026: \d+ stored, [\d.]+ now\)\.$/);
});

test("each failure has its own words and next step, and the prices held stay", async () => {
  const held = () => row().querySelector(".d").textContent;
  const before = held();
  const at = "2026-12-31T21:00:00+05:30";
  const cases = [
    [{ status: 401 }, /^Upstox refused the sign-in \(HTTP 401, UDAPI100050\)\. Sign out .* sign in again/],
    [{ status: 429 }, /^Upstox refused: too many requests .*Wait some minutes/],
    [{ status: 503 }, /^Upstox had an error of its own \(HTTP 503.*pull again in a few minutes/],
    [{ raise: "timeout" }, /^Upstox did not answer in time\. Check the internet connection/],
    [{ status: 404 }, /^Upstox has nothing at this address/],
    [{ status: 400 }, /^Upstox refused the request/],
    [{ first: "2026-06-01", scale: 2 }, /^Upstox's history is shorter than the one held, so the old prices were kept .*starts later \(1 Jun 2026, not 1 Jan 2026\)/],
  ];
  const words = new Set();
  for (const [over, expected] of cases) {
    plan({ at, last: "2026-12-31", scale: 0.5, ...over });
    const said = await pullAndRead();
    assert.match(said, expected);
    words.add(said);
    assert.deepEqual(beside(), ["Not asked for: NIFTYBEES (the Nifty 50 fund)."], "the company failed, so nothing more was asked");
    assert.equal(held(), before, "the old prices are still the ones held");
    assert.ok(row().classList.contains("amber"));
  }
  assert.equal(words.size, cases.length);
});

test("a failed try is remembered by the store: a new window still says it", async () => {
  plan({ at: "2026-12-31T21:05:00+05:30", last: "2026-12-31", scale: 0.5, raise: "timeout" });
  await pullAndRead();
  const { data } = await handlers.held(MADEUPCO);
  assert.equal(data.prices.last_try.outcome, "failed");
  // The same page opened afresh knows nothing of this window's pulls.
  const again = new JSDOM(readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8"));
  const second = mountApp(again.window.document, {
    state: async () => manager.state(),
    onState: () => {},
    findCompanies: (text) => handlers.findCompanies(text),
    report: (id) => handlers.report(id),
    held: (id) => handlers.held(id),
    checks: (id) => handlers.checks(id),
    upstox: { state: async () => session.state(), onState: () => {} },
  });
  const input = again.window.document.querySelector("#search");
  input.value = "MADEUPCO";
  await second.idle();
  input.dispatchEvent(new again.window.Event("input"));
  await second.idle();
  again.window.document.querySelector("button.pick").click();
  const { textContent: text } = await waitFor(() => again.window.document.querySelector(`.stp[data-kind="prices"]`), 5000, "the row");
  assert.match(text, /The last try, 31 Dec 2026, 21:05 IST, brought nothing: Upstox did not answer in time\. The prices held are from your last download\./);
  assert.match(text, /Upstox · last try failed/);
});

test("signed out and a session past 03:30 IST: the row says so, a pull asks nothing, and each has its own words", async () => {
  const before = asked().length;
  session.signOut();
  assert.match(row().textContent, /Prices from your last download, to 30 Dec 2026\. Sign in to Upstox to refresh\./);
  assert.equal($("#data-to").textContent, "Prices from your last download, to 30 Dec 2026. Sign in to Upstox to refresh.");
  assert.match(await pullAndRead(), /^You are signed out of Upstox\. Sign in at the top right, then pull again\.$/);
  await pick("BLANKCO");
  assert.match(row().textContent, /No price history for this company yet\. Sign in to Upstox to pull it\./);
  await pick("MADEUPCO");

  signIn();
  now.t = Date.parse("2026-12-25T03:30:00+05:30");
  assert.match(await pullAndRead(), /^Your Upstox session ended at 03:30 IST on 25 Dec 2026: Upstox ends every session at 03:30 IST\. Sign in again/);
  pushUpstox(session.state());
  assert.match(row().textContent, /Your Upstox session ended at 03:30 IST on 25 Dec 2026\. Prices from your last download/);
  now.t = T0;
  signIn("a token\nno header can carry");
  assert.match(await pullAndRead(), /^The Upstox sign-in is not one TipCheck can use/);
  assert.equal(asked().length, before);
  signIn();
});

test("a company with no current ISIN has nothing to click, and says why", async () => {
  await pick("NOISINCO");
  assert.ok(button().disabled);
  assert.match(row().textContent, /no current ISIN for this company, so Upstox cannot be asked/);
  await pick("ALOANBANK");
  // Another check did read these filings, so the gap is this card's alone.
  assert.match($(`section.card[data-card="price_reaction"]`).textContent, /7 results filings held, but this check has no answer from them/);
  const answer = await tell(pullPrices(NOISINCO));
  assert.deepEqual([answer.ok, answer.error], [false, "no_current_isin"]);
});

test("the renderer names a company and nothing else", async () => {
  const before = asked().length;
  for (const bad of ["1", "1/../2", 0, -1, 1.5, null, { id: 1 }]) assert.equal((await tell(pullPrices(bad))).error, "bad_request");
  assert.equal((await tell(pullPrices(99))).error, "no_such_company");
  assert.equal(asked().length, before);
});

test("the limit passes while the sidecar still finishes: a retry is told it is running, and a later one that all is in", async () => {
  await pick("BLANKCO");
  plan();
  hold();
  manager.timing.refreshTimeoutMs = 300;
  assert.match(await pullAndRead(), /^No answer in time, so TipCheck stopped waiting\. The pull may still finish by itself\. Wait a minute/);
  manager.timing.refreshTimeoutMs = DEFAULT_TIMING.refreshTimeoutMs;
  assert.match(await pullAndRead(), /^A pull for this company is already running, from before\. Wait a minute/);
  release();
  await waitFor(async () => (await handlers.held(BLANKCO)).data.prices.count > 0, 5000, "the sidecar to finish by itself");
  assert.match(await pullAndRead(), /^Nothing new: prices were already complete to 24 Dec 2026\.$/);
  assert.match(row().textContent, /days of prices held, 1 Jan 2026 to 24 Dec 2026/);
});

test("the sidecar dying mid-pull: the pull says so, the row waits for the store, and a new pull works", async () => {
  plan({ at: "2026-12-29T21:00:00+05:30", last: "2026-12-29" });
  hold();
  const before = asked().length;
  button().click();
  await waitFor(() => asked().length > before, 5000, "the request");
  manager.child.kill("SIGKILL");
  await waitFor(() => outcome() !== null, 5000, "the end of the pull");
  assert.match(outcome(), /^TipCheck's engine stopped during the pull\. A pull is kept whole or not at all\./);
  await waitFor(() => button().disabled, 5000, "the row to wait");
  assert.match(row().textContent, /The store is not ready, so nothing can be pulled/);
  release();
  await waitFor(() => !button().disabled, 10_000, "the store again");
  await app.idle();
  assert.match(row().textContent, /to 24 Dec 2026/, "nothing half-written");
  assert.equal(await pullAndRead(), "Topped up with 3 days, to 29 Dec 2026.");
});

test("the company, then the fund, then its sector index: in that order, and nothing already complete is asked for twice", async () => {
  const order = (from) => [...new Set(asked().slice(from).map(({ url }) => decodeURIComponent(url).split("/").at(-5)))];
  const at = { at: "2026-12-31T21:00:00+05:30", last: "2026-12-31" };
  plan(at);
  await pick("SOFTCO");
  assert.match(row().textContent, /fetches, one after another: this company's day prices, NIFTYBEES \(the Nifty 50 fund\) and Nifty IT\./);
  assert.doesNotMatch(row().textContent, /No sector index/);
  // The fund refuses: what came stays, the sector index is not asked for, and each of the three is named.
  plan({ ...at, only: "INF204KB14I2", status: 429 });
  let before = asked().length;
  assert.match(await pullAndRead(), /^First pull: \d+ days/);
  assert.match(beside()[0], /^NIFTYBEES \(the Nifty 50 fund\) did not come: Upstox refused: too many requests/);
  assert.equal(beside()[1], "Nifty IT: not asked for, because the one before it did not come.");
  assert.ok(row().classList.contains("amber"));
  assert.deepEqual(order(before), ["NSE_EQ|INE000E01011", "NSE_EQ|INF204KB14I2"]);
  assert.equal(asked().length - before, 3, "one refusal, and no request after it");
  assert.equal((await handlers.held(SOFTCO)).data.prices.last, "2026-12-31");
  // The next press asks only for what is not complete.
  plan(at);
  before = asked().length;
  assert.match(await pullAndRead(), /^Nothing new/);
  assert.match(beside()[1], /^Nifty IT: First pull: \d+ days/);
  assert.deepEqual(order(before), ["NSE_EQ|INF204KB14I2", "NSE_INDEX|Nifty IT"]);
  assert.match($(`#pull .stp[data-kind="comparison"]`).textContent, /NIFTYBEES \(the Nifty 50 fund\): \d+ days held.*Nifty IT: \d+ days held/);
  before = asked().length;
  await pullAndRead();
  assert.equal(asked().length, before, "all three are complete");
  // Another company finds the fund complete already.
  await pick("ALOANBANK");
  await pullAndRead();
  assert.deepEqual(order(before), ["NSE_EQ|INE000D01013"]);
  await pick("BLANKCO");
});

test("a session that ends between two of the three stops there", async () => {
  const calls = [];
  const sidecar = {
    request: async (path, refresh) => {
      calls.push(path);
      return { status: 200, body: refresh ? { what: "nothing_new" } : { pulls: [{ route: "niftybees", name: "the fund" }, { route: "nifty-it", name: "Nifty IT" }] } };
    },
  };
  const tokens = [TOKEN, TOKEN, null];
  const answer = await makePullHandler(sidecar, { tokenForRefresh: () => tokens.shift() ?? null, state: () => ({ endedAt: "2026-12-25T03:30:00+05:30" }) })(1);
  assert.deepEqual(calls, ["/companies/1/held", "/companies/1/prices/refresh"]);
  assert.deepEqual(answer.data.benchmarks.map((b) => [b.state, b.error]), [["failed", "session_ended"], ["not_asked", undefined]]);
  assert.match(benchmarkWords(answer.data.benchmarks[0]), /^the fund did not come: Your Upstox session ended at 03:30 IST/);
});

test("a sidecar that prints the token in two pieces is hidden by the log", async () => {
  plan({ at: "2026-12-30T21:00:00+05:30", last: "2026-12-30", print_token: true });
  await pullAndRead();
  await waitFor(() => /a bug printing <token> in two pieces/.test(readFileSync(paths.log, "utf8")), 3000, "the line");
});

test("quitting mid-pull is prompt and clean, and leaves the store as it was", async () => {
  plan({ at: "2026-12-31T21:00:00+05:30", last: "2026-12-31" });
  hold();
  const before = asked().length;
  button().click();
  await waitFor(() => asked().length > before, 5000, "the request");
  const started = Date.now();
  await manager.stop();
  assert.ok(Date.now() - started < 4000);
  release();
  assert.doesNotMatch(readFileSync(paths.log, "utf8").split("status: running -> stopping").at(-1), /SIGKILL|crash:/);
  await waitFor(() => outcome() !== null, 5000, "the pull to end");
  await manager.start();
  await waitFor(() => manager.state().store?.state === "ready", 10_000, "the store");
  assert.equal((await tell(handlers.held(BLANKCO))).data.prices.last, "2026-12-30");
  await app.idle();
});

test("the token is nowhere: not in an answer, a state, the page, the log or the user-data folder", () => {
  const files = readdirSync(userData, { recursive: true }).map((f) => join(userData, String(f))).filter((f) => statSync(f).isFile());
  assert.ok(files.some((f) => f.endsWith(".gz")) && files.includes(paths.db) && files.includes(paths.log));
  assert.ok(files.some((f) => f.endsWith(".sealed")), "the sealed session is there, and sealed");
  assert.ok(asked().length > 10 && seen.length > 50);
  const secret = "recognisable-secret";
  for (const f of files) {
    const bytes = readFileSync(f);
    assert.ok(!(f.endsWith(".gz") ? gunzipSync(bytes) : bytes).includes(secret), f);
  }
  assert.ok(!JSON.stringify(seen).includes(secret), "an answer or a state");
  assert.ok(!manager.opts.log.lines().join("\n").includes(secret), "the log's ring");
  assert.ok(!dom.serialize().includes(secret), "the page");
  assert.ok(!JSON.stringify(process.env).includes(secret), "the environment");
});

test("a sidecar that repeated the token would be stopped at main", async () => {
  const leaky = { request: async () => ({ status: 500, body: { error: "internal", reason: `quoting ${TOKEN}` } }) };
  assert.deepEqual(await makePullHandler(leaky, session)(1), { ok: false, error: "internal", reason: null });
});

test("the words for every error the pull can end in are its own; an unknown one still says something", () => {
  const errors = [
    "signed_out", "session_ended", "upstox_token_required", "prices_token_refused", "prices_rate_limited", "prices_unavailable",
    "prices_absent", "prices_malformed", "prices_short", "prices_overtaken", "prices_store", "refresh_running", "refresh_timed_out",
    "refresh_cut", "no_current_isin", "store_preparing", "store_failed", "no_such_company", "internal",
  ];
  const words = errors.map((e) => failureWords(e, null));
  assert.equal(new Set(words).size, errors.length);
  for (const w of words) assert.match(w, /^[A-Z].*\.$/);
  assert.match(failureWords("something_new", "why"), /failed inside TipCheck \(why\)/);
  const nothing = { what: "nothing_new", bars: 250, first_date: "2026-01-01", last_date: "2026-12-24", checked_through: "2026-12-27", volume_differences: 1 };
  assert.equal(outcomeWords(nothing), "Nothing new: prices were already complete to 24 Dec 2026, and Upstox has no later day up to 27 Dec 2026. Upstox now gives another volume for 1 day already held; the prices agree, so the held ones stay.");
  assert.equal(when("2026-12-14T00:00:00+05:30"), "14 Dec 2026");
});
