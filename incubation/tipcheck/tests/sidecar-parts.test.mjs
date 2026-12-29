// The pure pieces around the sidecar: the ready-line parse, the launch-mode order, the environment
// the token travels in, the log's redaction, where the store lives, and the bridge's argument checks.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { load, ROOT, tempDir } from "./helpers.mjs";

const { parseReadyLine, LineSplitter } = await load("src/main/sidecar/handshake.js");
const { resolveLaunch, sidecarEnv, latestSeedPack, NoSidecar } = await load("src/main/sidecar/launch.js");
const { SidecarLog, RING_SIZE, ROLL_BYTES } = await load("src/main/sidecar/log.js");
const { SidecarUnavailable } = await load("src/main/sidecar/manager.js");
const { makeHandlers, CARD_IDS } = await load("src/main/bridge.js");
const { appPaths } = await load("src/main/paths.js");

// --- the handshake -------------------------------------------------------------------------------

test("the ready line gives the port; anything else gives null", () => {
  assert.equal(parseReadyLine('{"event":"ready","port":53121}'), 53121);
  assert.equal(parseReadyLine('  {"event": "ready", "port": 8000}\r'), 8000);
  for (const line of [
    "[sidecar] serving",
    '{"event":"ready"}',
    '{"event":"ready","port":"8000"}',
    '{"event":"ready","port":0}',
    '{"event":"ready","port":70000}',
    '{"event":"ready","port":80.5}',
    '{"event":"started","port":8000}',
    "null",
    "[1,2]",
  ]) {
    assert.equal(parseReadyLine(line), null, line);
  }
});

test("lines are reassembled across chunks, whatever the line ending", () => {
  const s = new LineSplitter();
  assert.deepEqual(s.push('noise\n{"event":"re'), ["noise"]);
  assert.deepEqual(s.push('ady","port":9}\r\nmore'), ['{"event":"ready","port":9}']);
  assert.deepEqual(s.push("\n\n"), ["more"]);
  assert.deepEqual(s.push("tail"), []);
  assert.deepEqual(s.flush(), ["tail"]);
});

// --- the three launch modes ------------------------------------------------------------------------

const ctx = (over = {}) => ({
  packaged: true,
  resourcesPath: "/Applications/TipCheck.app/Contents/Resources",
  repoRoot: "/src/tipcheck",
  platform: "darwin",
  env: {},
  exists: () => false,
  ...over,
});
const ARGS = { db: "/u/tipcheck.sqlite", seed: "/r/seed/2026-12-v1" };
const R = "/Applications/TipCheck.app/Contents/Resources/sidecar";

test("packaged: the embedded Python comes first, isolated and never writing bytecode", () => {
  const launch = resolveLaunch(ctx({ exists: () => true }), ARGS);
  assert.equal(launch.mode, "embedded");
  assert.equal(launch.command, `${R}/python/bin/python3`);
  assert.deepEqual(launch.args, ["-I", "-B", `${R}/app/main.py`, "--db", ARGS.db, "--seed", ARGS.seed, "--watch-stdin"]);
  assert.equal(launch.cwd, `${R}/app`);
});

test("packaged: the PyInstaller --onedir build when there is no embedded Python", () => {
  const launch = resolveLaunch(ctx({ exists: (p) => p.endsWith("tipcheck-sidecar/tipcheck-sidecar") }), ARGS);
  assert.equal(launch.mode, "pyinstaller");
  assert.equal(launch.command, `${R}/tipcheck-sidecar/tipcheck-sidecar`);
  assert.deepEqual(launch.args, ["--db", ARGS.db, "--seed", ARGS.seed, "--watch-stdin"]);

  const win = resolveLaunch(ctx({ platform: "win32", resourcesPath: "C:/TipCheck/resources", exists: (p) => p.endsWith(".exe") && p.includes("tipcheck-sidecar") }), ARGS);
  assert.equal(win.mode, "pyinstaller");
  assert.match(win.command, /tipcheck-sidecar[\\/]tipcheck-sidecar\.exe$/);
});

test("packaged: an embedded Python without its entry script does not count", () => {
  const launch = resolveLaunch(ctx({ exists: (p) => p.includes("python") || p.endsWith("tipcheck-sidecar/tipcheck-sidecar") }), ARGS);
  assert.equal(launch.mode, "pyinstaller");
});

test("packaged: a bundle with no sidecar is refused, never run on the machine's python3", () => {
  assert.throws(() => resolveLaunch(ctx(), ARGS), NoSidecar);
});

test("development: TIPCHECK_PYTHON, else the checkout's .venv, else python3, running bin/tipcheck-sidecar", () => {
  const dev = (over) => resolveLaunch(ctx({ packaged: false, ...over }), ARGS);
  const entry = ["-B", "/src/tipcheck/bin/tipcheck-sidecar", "--db", ARGS.db, "--seed", ARGS.seed, "--watch-stdin"];
  assert.deepEqual(dev({ env: { TIPCHECK_PYTHON: "/opt/py312/bin/python3" } }), {
    mode: "dev", command: "/opt/py312/bin/python3", args: entry, cwd: "/src/tipcheck",
  });
  assert.equal(dev({ exists: (p) => p === "/src/tipcheck/.venv/bin/python" }).command, "/src/tipcheck/.venv/bin/python");
  assert.equal(dev({}).command, "python3");
  assert.equal(dev({ platform: "win32" }).command, "python");
  // Resources that happen to hold a sidecar are ignored outside a packaged app.
  assert.equal(dev({ exists: (p) => p.startsWith(R) }).mode, "dev");
});

test("the token travels in the environment, never the arguments, and PYTHON* variables are dropped", () => {
  const env = sidecarEnv({ PATH: "/bin", PYTHONPATH: "/evil", PYTHONHOME: "/evil", pythonstartup: "/evil.py", TIPCHECK_SIDECAR_TOKEN: "stale" }, "t".repeat(64));
  assert.equal(env.TIPCHECK_SIDECAR_TOKEN, "t".repeat(64));
  assert.equal(env.PATH, "/bin");
  assert.equal(env.PYTHONPATH, undefined);
  assert.equal(env.PYTHONHOME, undefined);
  assert.equal(env.pythonstartup, undefined);
  assert.equal(env.PYTHONNOUSERSITE, "1");
  assert.equal(env.PYTHONDONTWRITEBYTECODE, "1");
  for (const mode of [ctx({ exists: () => true }), ctx({ packaged: false })]) {
    assert.ok(!resolveLaunch(mode, ARGS).args.some((a) => a.includes("t".repeat(16))));
  }
});

test("the newest seed pack is the one loaded", () => {
  const list = () => ["README.md", "2026-12-v1", "2027-03-v1", "2026-12-v10", "2026-12-v2"];
  assert.equal(latestSeedPack("/r/seed", list), "/r/seed/2027-03-v1");
  assert.equal(latestSeedPack("/r/seed", () => ["2026-12-v2", "2026-12-v10"]), "/r/seed/2026-12-v10");
  assert.equal(latestSeedPack("/r/seed", () => []), null);
  assert.equal(latestSeedPack(join(ROOT, "..", "..", "seed"), readdirSync), join(ROOT, "..", "..", "seed", "2026-12-v1"));
});

test("the store and the log live under user data; the seed comes from the bundle or the checkout", () => {
  const packaged = appPaths({ userData: "/u/TipCheck", packaged: true, resourcesPath: "/app/Resources", appPath: "/app/Resources/app.asar" });
  assert.equal(packaged.db, "/u/TipCheck/tipcheck.sqlite");
  assert.equal(packaged.log, "/u/TipCheck/logs/sidecar.log");
  assert.equal(packaged.seedRoot, "/app/Resources/seed");
  const dev = appPaths({ userData: "/u/dev", packaged: false, resourcesPath: "/x", appPath: "/src/tipcheck/incubation/tipcheck" });
  assert.equal(dev.seedRoot, "/src/tipcheck/seed");
  assert.equal(dev.repoRoot, "/src/tipcheck");
});

// --- the log -------------------------------------------------------------------------------------

test("the log redacts the token, keeps a ring, appends across spawns and rolls when large", () => {
  const dir = tempDir("log");
  const file = join(dir, "logs", "sidecar.log");
  const seen = [];
  const log = new SidecarLog(file, () => new Date("2026-12-14T10:00:00Z"), (l) => seen.push(l));
  log.redact("s3cr3t-token");
  log.write("spawn: python --x s3cr3t-token and s3cr3t-token");
  assert.equal(log.lines()[0], "[2026-12-14T10:00:00.000Z] spawn: python --x <token> and <token>");
  assert.equal(seen.length, 1);
  for (let i = 0; i < RING_SIZE + 5; i++) log.write(`line ${i}`);
  assert.equal(log.lines().length, RING_SIZE);
  assert.ok(!readFileSync(file, "utf8").includes("s3cr3t"));

  writeFileSync(file, "x".repeat(ROLL_BYTES + 1));
  new SidecarLog(file).write("after the roll");
  assert.equal(statSync(`${file}.1`).size, ROLL_BYTES + 1);
  assert.match(readFileSync(file, "utf8"), /after the roll\n$/);
});

test("the log hides both tokens at once, the earlier ones too, and one split across chunks", () => {
  const log = new SidecarLog(null);
  const sidecar = "a1".repeat(32);
  const [first, second] = ["upstox.FIRST-token", "upstox.FIRST-token.and-more"];
  for (const secret of [sidecar, first, second, first]) log.redact(secret);
  log.write(`one ${sidecar} two ${first} three ${second}`);
  assert.match(log.lines()[0], /\] one <token> two <token> three <token>$/);

  // Read in chunks: the splitter gives the log whole lines, so a token cut in two is one again.
  const lines = new LineSplitter((text) => log.clean(text));
  assert.deepEqual(lines.push(`said ${second.slice(0, 9)}`), []);
  for (const line of lines.push(`${second.slice(9)} aloud\n`)) log.write(line);
  assert.match(log.lines()[1], /\] said <token> aloud$/);

  // A runaway line is cut to its last 64 KB. Wherever the cut falls, it leaves no half of a token.
  for (const after of [64 * 1024 - 5, 64 * 1024 - 12]) {
    const runaway = new LineSplitter((text) => log.clean(text));
    runaway.push(`${"x".repeat(100)}${second}`);
    runaway.push("y".repeat(after));
    const [line] = runaway.push("\n");
    assert.doesNotMatch(line, /upstox|FIRST|and-more|more/);
  }
});

test("the log rolls mid-session once one instance writes past the limit", () => {
  const dir = tempDir("log-roll");
  const file = join(dir, "sidecar.log");
  const log = new SidecarLog(file);
  const line = "y".repeat(1000);
  let writes = 0;
  while (!existsSync(`${file}.1`) && writes < 2 * ROLL_BYTES / 1000) {
    log.write(line);
    writes++;
  }
  assert.ok(existsSync(`${file}.1`), "the file never rolled");
  assert.ok(statSync(`${file}.1`).size > ROLL_BYTES);
  log.write("after the mid-session roll");
  assert.match(readFileSync(file, "utf8"), /^\[[^\]]+\] after the mid-session roll\n$/);
});

// --- the bridge: main's answers to the renderer -----------------------------------------------------

function fakeSidecar(reply) {
  const asked = [];
  return {
    asked,
    state: () => ({ sidecar: "running", restarts: 0, maxRestarts: 5, lastError: null, store: null }),
    start: async () => asked.push("start"),
    request: async (path) => {
      asked.push(path);
      return reply(path);
    },
  };
}

test("the bridge checks every argument before it asks the sidecar", async () => {
  const sidecar = fakeSidecar(() => ({ status: 200, body: {} }));
  const h = makeHandlers(sidecar);
  for (const bad of [undefined, 7, "", "   ", "x".repeat(65)]) {
    assert.equal((await h.findCompanies(bad)).error, "bad_request");
  }
  for (const bad of [0, -1, 1.5, "1", null, 1e10]) assert.equal((await h.report(bad)).error, "bad_request");
  for (const bad of [0, "1", null, "1/prices/refresh"]) assert.equal((await h.held(bad)).error, "bad_request");
  assert.equal((await h.history(1, "results_quality; DROP")).error, "bad_request");
  assert.equal((await h.history(1, "breakout_gates")).error, "bad_request");
  assert.deepEqual(sidecar.asked, []);

  await h.findCompanies("  PVR & co ");
  await h.report(625);
  await h.held(625);
  for (const card of CARD_IDS) await h.history(625, card);
  assert.deepEqual(sidecar.asked, [
    "/companies?q=PVR%20%26%20co",
    "/companies/625/report",
    "/companies/625/held",
    ...CARD_IDS.map((c) => `/companies/625/history/${c}`),
  ]);
  assert.equal(CARD_IDS.length, 8);
});

test("the bridge turns every outcome into data or an error in words, never a throw", async () => {
  const h = makeHandlers(
    fakeSidecar((path) => {
      if (path.includes("/1/")) return { status: 200, body: { company: 1 } };
      if (path.includes("/2/")) return { status: 503, body: { error: "store_preparing", reason: null } };
      if (path.includes("/3/")) throw new SidecarUnavailable("restarting");
      throw new Error("socket hang up");
    }),
  );
  assert.deepEqual(await h.report(1), { ok: true, data: { company: 1 } });
  assert.deepEqual(await h.report(2), { ok: false, error: "store_preparing", reason: null });
  assert.deepEqual(await h.report(3), { ok: false, error: "sidecar_unavailable", reason: "the sidecar is restarting" });
  assert.deepEqual(await h.report(4), { ok: false, error: "sidecar_request_failed", reason: "socket hang up" });
});
