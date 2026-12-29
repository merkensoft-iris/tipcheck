// The one screen, end to end without Electron: the renderer mounted in jsdom on index.html, its
// bridge answered by main's handlers (bridge.ts) through the real SidecarManager, which starts the
// real Python sidecar in its development launch mode over a fresh user-data directory - so the first
// run builds the store from the committed seed pack, as the app's own first run does. Then: pick a
// company, read its report, open a card's History. No Electron process, no network beyond loopback.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { JSDOM } from "jsdom";
import { load, PYTHON, ROOT, tempDir, waitFor } from "./helpers.mjs";

const { SidecarManager } = await load("src/main/sidecar/manager.js");
const { SidecarLog } = await load("src/main/sidecar/log.js");
const { resolveLaunch, sidecarEnv, latestSeedPack } = await load("src/main/sidecar/launch.js");
const { makeHandlers } = await load("src/main/bridge.js");
const { appPaths } = await load("src/main/paths.js");
const { mountApp, cardFacts } = await load("src/renderer/app.js");

const userData = tempDir("userdata");
const paths = appPaths({ userData, packaged: false, resourcesPath: "/nowhere", appPath: ROOT });
const listeners = [];
let manager;
let dom;
let app;

before(async () => {
  manager = new SidecarManager({
    fetch,
    log: new SidecarLog(paths.log),
    onChange: (s) => listeners.forEach((fn) => fn(s)),
    spawnSpec: (token) => {
      const launch = resolveLaunch(
        { packaged: false, resourcesPath: "/nowhere", repoRoot: paths.repoRoot, platform: process.platform, env: { TIPCHECK_PYTHON: PYTHON }, exists: existsSync },
        { db: paths.db, seed: latestSeedPack(paths.seedRoot, readdirSync) },
      );
      assert.equal(launch.mode, "dev");
      return { command: launch.command, args: launch.args, cwd: launch.cwd, env: sidecarEnv(process.env, token) };
    },
  });
  const handlers = makeHandlers(manager);
  // The preload's surface, answered the way main's ipcMain handlers answer it.
  const bridge = {
    state: async () => handlers.state(),
    onState: (fn) => listeners.push(fn),
    findCompanies: (text) => handlers.findCompanies(text),
    report: (id) => handlers.report(id),
    history: (id, check) => handlers.history(id, check),
    restartSidecar: () => handlers.restart(),
    logs: async () => [],
  };
  const html = readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8");
  dom = new JSDOM(html);
  dom.window.fetch = () => {
    throw new Error("the renderer must not fetch");
  };
  app = mountApp(dom.window.document, bridge);
  void manager.start();
  // The first run builds the store from the seed: seconds here, maybe a minute on a slow disk.
  await waitFor(() => manager.state().store?.state === "ready", 240_000, "the store");
  await app.idle();
});

after(async () => {
  await manager?.stop();
});

const doc = () => dom.window.document;
const $ = (sel) => doc().querySelector(sel);
const $$ = (sel) => [...doc().querySelectorAll(sel)];
const facts = (card) =>
  Object.fromEntries($$(`section.card[data-card="${card}"] dl.facts > div`).map((row) => [row.querySelector("dt").textContent, row.querySelector("dd")]));

async function pick(text, name) {
  const input = $("#search");
  input.value = text;
  input.dispatchEvent(new dom.window.Event("input"));
  await waitFor(() => $$("button.pick").length > 0, 10_000, `results for ${text}`);
  await app.idle();
  const button = $$("button.pick").find((b) => b.querySelector(".sym").textContent === name);
  assert.ok(button, `${name} is offered for "${text}"`);
  button.click();
  await waitFor(() => $("header.company h2")?.textContent === name, 10_000, `${name}'s report`);
  await app.idle();
}

test("the first run built the store under user data, and the status line says it is ready", () => {
  assert.ok(existsSync(paths.db), "the store is under the user-data directory");
  assert.ok(paths.db.startsWith(userData));
  assert.equal(manager.state().store.built_from_seed, true);
  assert.match($("#status").textContent, /Store ready · seed 2026-12-v2/);
  assert.equal($("#search").disabled, false);
});

test("an old symbol finds the company, and its report shows the eight cards in order", async () => {
  await pick("PVR", "PVRINOX");
  assert.ok($("button.pick .tag")?.textContent.includes("found by"), "the match says which alias found it");
  assert.deepEqual(
    $$("section.card h3").map((h) => h.textContent),
    [
      "1 · Results quality",
      "2 · How price took past results",
      "3 · Shareholding and pledges",
      "4 · Breakouts and base",
      "5 · Against the market",
      "6 · Valuation",
      "7 · Balance sheet and cash",
      "8 · Risks and news",
    ],
  );
  const reaction = facts("price_reaction");
  assert.equal(reaction["Moved with the results"].textContent, "4 of 8");
  assert.equal(reaction["Barely moved"].textContent, "2 of 8");
  assert.equal(reaction["Moved against them"].textContent, "1 of 8");
  assert.equal(reaction["Not judged"].textContent, "1 of 8");
  assert.equal(facts("valuation")["P/E"].textContent, "23.4");
  assert.equal(facts("results_quality")["Profit"].textContent, "₹263.1 cr against ₹105.5 cr");
  assert.equal(facts("results_quality")["Underneath"].textContent, "no signs against the headline");
  assert.match($(`section.card[data-card="price_reaction"] p.run`).textContent, /imported from the study results-reaction-18-v4-forward · data to 30 Sep 2026/);
  assert.match($("p.note").textContent, /no overall score/);
});

test("NAZARA reads the Phase 1 figures", async () => {
  await pick("NAZ", "NAZARA");
  const vs = facts("vs_market");
  assert.equal(vs["Beat the Nifty, a month after results"].textContent, "3 of 6");
  assert.equal(vs["Beat the Nifty, three months after"].textContent, "4 of 6");
  const val = facts("valuation");
  assert.equal(val["P/E"].textContent, "1,175.6");
  assert.equal(val["P/E against its own median"].textContent, "10.8×");
  const sh = facts("shareholding");
  assert.equal(sh["Promoters hold"].textContent, "33.98% at 30 Sep 2026");
  assert.equal(sh["Pledged, of promoters' shares"].textContent, "87.7%");
  assert.equal(sh["Pledged, of all shares"].textContent, "29.8%");
  assert.equal(facts("results_quality")["Underneath"].textContent, "weaker underneath: tax rate lower");
  assert.equal(facts("results_quality")["Profit"].textContent, "₹35.4 cr against −₹33.9 cr");
});

test("a quarter whose filing reports only the half-year says so, with what the filing does report", async () => {
  await pick("AARTIIND", "AARTIIND");
  const card = facts("results_quality");
  const missing = "not in the filing: it reports only the six months to 30 Sep 2026";
  assert.match(card["Latest quarter"].textContent, /^Jul–Sep 2026, consolidated/);
  assert.ok(card["Profit"].textContent.startsWith(missing));
  assert.equal(card["Revenue"].textContent, missing);
});

test("a figure worked out from the half-year carries how it was worked out", () => {
  const ok = (name, value, text = null) => ({ name, value, text, status: "ok", reason: null });
  const latest = {
    result: { subject: "release/2025-09-30/C", status: "ok", code: "up", reason: null },
    measures: {
      profit: ok("profit", 392270000, "half-year less June"),
      profit_base: ok("profit_base", 100000000),
      revenue: ok("revenue", 5380630000, "half-year less June"),
    },
  };
  const shown = Object.fromEntries(cardFacts({ results_quality: { latest, releases: [latest] } }, "results_quality"));
  assert.equal(shown["Profit"].text, "₹39.2 cr (half-year less June) against ₹10.0 cr");
  assert.equal(shown["Revenue"].text, "₹538.1 cr (half-year less June)");
});

test("History lists the check's runs newest first, each with the answers it wrote", async () => {
  await pick("NAZARA", "NAZARA");
  const card = $(`section.card[data-card="price_reaction"]`);
  const details = card.querySelector("details.history");
  details.open = true;
  details.dispatchEvent(new dom.window.Event("toggle"));
  await waitFor(() => card.querySelector(".hrun"), 10_000, "the run log");
  await app.idle();
  const runs = [...card.querySelectorAll(".hrun")];
  const ids = runs.map((r) => Number(r.dataset.runId));
  assert.deepEqual(ids, [...ids].sort((a, b) => b - a));
  assert.match(runs[0].querySelector("p").textContent, /^done 14 Dec 2026 · imported from the study results-reaction-18-v4-forward · data to 30 Sep 2026 · added 23, overwrote 0, kept 0$/);
  const written = [...runs[0].querySelectorAll("li")].map((li) => li.textContent);
  assert.equal(written.length, 23);
  // Gaps carry their kind and reason; nothing reads as 0.
  assert.ok(written.includes("Jan–Mar 2021, consolidated: before price history: the price history the study used starts 1 February 2025"));
  assert.ok(written.includes("Jul–Sep 2026, consolidated: ignored"));
});

test("a value the import held back says so, with why, instead of a number", async () => {
  await pick("HAVELLS", "HAVELLS");
  const pe = facts("valuation")["P/E"];
  assert.equal(pe.className, "na");
  assert.match(pe.textContent, /^held back: events\.csv carries this valuation but not the close/);
  for (const dd of $$("dd.na")) assert.doesNotMatch(dd.textContent, /^[−-]?0(\.0+)?$/);
});

test("a company with nothing stored for a check gets a dashed card that says so", async () => {
  await pick("3MINDIA", "3MINDIA");
  const card = $(`section.card[data-card="shareholding"]`);
  assert.ok(card.classList.contains("absent"));
  assert.equal(card.querySelector("p.run").textContent, "Not run for this company: no stored answer.");
  assert.equal(facts("shareholding")["Latest quarter-end filing"].textContent, "no shareholding filing stored");
  assert.equal(card.querySelector("details.history"), null);
});

test("a company with no judged release gets a dashed price card that names the gap, not 0 of 0", async () => {
  await pick("AAVAS", "AAVAS");
  const card = $(`section.card[data-card="price_reaction"]`);
  assert.ok(card.classList.contains("absent"));
  assert.equal(card.querySelector("p.run").textContent, "Not run for this company: no stored answer.");
  const reaction = facts("price_reaction");
  assert.deepEqual(Object.keys(reaction), ["Releases judged"]);
  assert.equal(reaction["Releases judged"].className, "na");
  assert.equal(reaction["Releases judged"].textContent, "no release stored");
  assert.doesNotMatch(card.textContent, /\b0 of 0\b/);
});

test("a symbol the store does not hold is answered in words", async () => {
  const input = $("#search");
  input.value = "ZZZNOTACOMPANY";
  input.dispatchEvent(new dom.window.Event("input"));
  await waitFor(() => $("#results p.na"), 10_000, "the no-match line");
  assert.equal($("#results p.na").textContent, "No company in the store starts with “ZZZNOTACOMPANY”.");
});

test("quitting stops the sidecar cleanly", async () => {
  await manager.stop();
  assert.equal(manager.state().sidecar, "stopped");
  const log = readFileSync(paths.log, "utf8");
  assert.match(log, /shutdown: POST \/shutdown sent/);
  assert.match(log, /exit: code=0/);
  assert.doesNotMatch(log, /SIGTERM|SIGKILL|crash:/);
});
