// "Kept on this computer": a company's stored answers open again after a restart with nobody signed
// in, the app's own run among them; and that report exports. End to end without Electron, over the
// real sidecar from the test-only entry, which can reach nothing but loopback.
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import { hostname } from "node:os";
import { join } from "node:path";
import { JSDOM } from "jsdom";
import { load, PYTHON, ROOT, tempDir, waitFor, withFakeUpstox } from "./helpers.mjs";

const { SidecarManager } = await load("src/main/sidecar/manager.js");
const { SidecarLog } = await load("src/main/sidecar/log.js");
const { resolveLaunch, sidecarEnv, latestSeedPack } = await load("src/main/sidecar/launch.js");
const { makeHandlers } = await load("src/main/bridge.js");
const { makeExportHandler } = await load("src/main/export.js");
const { appPaths } = await load("src/main/paths.js");
const { fillPalette } = await load("src/shared/palette.js");
const { mountApp } = await load("src/renderer/app.js");

const userData = tempDir("kept");
const paths = appPaths({ userData, packaged: false, resourcesPath: "/nowhere", appPath: ROOT });
const SIGNED_OUT = { keys: "none", keychainProblem: null, redirectUri: "", phase: "signed_out", account: null, expiresAt: null, endedAt: null, error: null };
const page = fillPalette(readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8"));
const file = join(userData, "exported.html");
const tokens = [];
let running;

/** The app from nothing: a new sidecar process, a new window, nobody signed in. */
async function start() {
  const listeners = [];
  const log = new SidecarLog(paths.log);
  const manager = new SidecarManager({
    fetch,
    log,
    onChange: (s) => listeners.forEach((fn) => fn(s)),
    spawnSpec: (token) => {
      tokens.push(token);
      const launch = resolveLaunch(
        { packaged: false, resourcesPath: "/nowhere", repoRoot: paths.repoRoot, platform: process.platform, env: { TIPCHECK_PYTHON: PYTHON }, exists: existsSync },
        { db: paths.db, seed: latestSeedPack(paths.seedRoot, readdirSync) },
      );
      return { command: launch.command, args: withFakeUpstox(launch).args, cwd: launch.cwd, env: { ...sidecarEnv(process.env, token), FAKE_UPSTOX_DIR: userData } };
    },
  });
  running = manager;
  const handlers = makeHandlers(manager);
  const dom = new JSDOM(page);
  const app = mountApp(dom.window.document, {
    ...handlers,
    state: async () => handlers.state(),
    onState: (fn) => listeners.push(fn),
    exportCheck: makeExportHandler({ choose: async () => file, write: (path, text) => writeFile(path, text, "utf8"), clean: (t) => log.clean(t) }),
    upstox: { state: async () => SIGNED_OUT, onState: () => {} },
    logs: async () => log.lines(),
  });
  void manager.start();
  await waitFor(() => manager.state().store?.state === "ready", 240_000, "the store");
  await app.idle();
  const $ = (sel) => dom.window.document.querySelector(sel);
  $("#search").value = "NAZARA";
  $("#search").dispatchEvent(new dom.window.Event("input"));
  await waitFor(() => $("button.pick"), 10_000, "the company");
  $("button.pick").click();
  await waitFor(() => $("header.company h2")?.textContent === "NAZARA", 10_000, "its report");
  await app.idle();
  await waitFor(() => $("#checks button"), 10_000, "the checks");
  return { manager, app, $, report: () => $("#report").innerHTML };
}

after(() => running?.stop());

test("the answers a run wrote open again after a restart, with nobody signed in, and export from there", async () => {
  const first = await start();
  const imported = first.report();
  first.$("#checks button").click();
  await waitFor(async () => {
    await first.app.idle();
    return /^partial/.test(first.$('#checks .stp[data-check="results_quality"] .s').textContent);
  }, 120_000, "the run to end");
  await first.app.idle();
  const kept = first.report();
  assert.notEqual(kept, imported, "the run changed what is shown");
  assert.match(kept, /run in the app, 1\.0\.0/);
  await first.manager.stop();

  const second = await start();
  assert.equal(second.manager.state().store.built_from_seed, false, "the store was opened, not built again");
  assert.equal(second.report(), kept, "the same report, word for word");
  assert.ok(!existsSync(paths.credentials), "no sign-in was ever kept");

  second.$(".export button").click();
  await waitFor(() => /^Saved/.test(second.$(".export [role=status]").textContent), 10_000, "the export");
  const html = readFileSync(file, "utf8");
  const doc = new JSDOM(html).window.document;
  assert.equal(doc.querySelectorAll("section.card").length, 8);
  assert.match(doc.body.textContent, /seed 2026-12-v2/);
  for (const row of [...doc.querySelectorAll(".from dd")]) assert.ok(row.textContent.trim());
  assert.equal(new Set(tokens).size, 2);
  for (const secret of [...tokens, userData, paths.repoRoot, ...(hostname().length > 7 ? [hostname()] : [])]) assert.ok(!html.includes(secret), "no token, path or computer name");
  assert.doesNotMatch(html, /\/home\/|\/Users\/|sidecar\.log|\[\d{4}-\d\d-\d\dT/);
  await second.manager.stop();
});
