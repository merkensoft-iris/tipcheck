// The SidecarManager against a fake sidecar process (fixtures/fake-sidecar.mjs): a real child, a real
// loopback server and real signals, with millisecond timings. The handshake, the per-spawn token, a
// health failure's restart with backoff and its cap, the restart count's reset after a healthy
// spell, and the shutdown sequence - /shutdown, then SIGTERM, then SIGKILL.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { events, FAKE, load, tempDir, waitFor } from "./helpers.mjs";

const { SidecarManager, SidecarUnavailable, RefreshTimedOut, RefreshCut, DEFAULT_TIMING } = await load("src/main/sidecar/manager.js");
const { SidecarLog } = await load("src/main/sidecar/log.js");
const { sidecarEnv } = await load("src/main/sidecar/launch.js");

const FAST = {
  handshakeTimeoutMs: 1500,
  startupHealthAttempts: 25,
  startupHealthIntervalMs: 20,
  healthIntervalMs: 40,
  healthTimeoutMs: 300,
  healthFailuresToRestart: 3,
  initialBackoffMs: 50,
  maxRestarts: 3,
  healthyResetMs: 60_000,
  requestTimeoutMs: 2000,
  refreshTimeoutMs: 4000,
  shutdownRequestMs: 500,
  exitWaitMs: 400,
};

function harness(plan, timing = {}, command = process.execPath) {
  const dir = tempDir("fake");
  const changes = [];
  const log = new SidecarLog(join(dir, "sidecar.log"));
  const mgr = new SidecarManager({
    spawnSpec: (token) => ({
      command,
      args: [FAKE],
      cwd: dir,
      env: { ...sidecarEnv({ ...process.env, PYTHONPATH: "/somewhere/else" }, token), FAKE_DIR: dir, FAKE_PLAN: JSON.stringify(plan) },
    }),
    fetch,
    log,
    timing: { ...FAST, ...timing },
    onChange: (s) => changes.push(s),
  });
  const statusIs = (status, ms = 5000) => waitFor(() => mgr.state().sidecar === status, ms, `status ${status}`);
  const starts = () => events(dir).filter((e) => e.event === "start");
  return { dir, mgr, changes, log, statusIs, starts, logText: () => readFileSync(join(dir, "sidecar.log"), "utf8") };
}

const alive = (pid) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
};

test("start: the ready line gives the port, /health answers, and the store state is kept", async (t) => {
  const h = harness([{}]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  assert.equal(h.mgr.state().sidecar, "running");
  assert.equal(h.mgr.state().store.seed_version, "fake");
  assert.deepEqual(h.changes.map((s) => s.sidecar).filter((s, i, a) => s !== a[i - 1]), ["starting", "running"]);
  assert.match(h.logText(), /stdout: fake sidecar 0 starting/);
  assert.match(h.logText(), /ready on 127\.0\.0\.1:\d+/);
});

test("start: a ready line split across two writes is still read", async (t) => {
  const h = harness([{ ready: "split" }]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  assert.equal(h.mgr.state().sidecar, "running");
  await waitFor(() => /stdout: after the ready line/.test(h.logText()), 2000, "the line after");
});

test("the token: fresh per spawn, in the environment only, sent on every request, never logged", async (t) => {
  const h = harness([{ crashAfterMs: 150 }, {}]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  const { status, body } = await h.mgr.request("/companies?q=NAZARA");
  assert.deepEqual({ status, body }, { status: 200, body: { path: "/companies?q=NAZARA" } });
  await waitFor(() => h.starts().length === 2 && h.mgr.state().sidecar === "running", 5000, "the restart");

  const [first, second] = h.starts();
  assert.match(first.token, /^[0-9a-f]{64}$/);
  assert.match(second.token, /^[0-9a-f]{64}$/);
  assert.notEqual(first.token, second.token);
  for (const s of [first, second]) {
    assert.ok(!s.argv.some((a) => a.includes(s.token)));
    assert.equal(s.pythonpath, null, "a user's PYTHONPATH never reaches the sidecar");
    assert.ok(!h.logText().includes(s.token));
  }
  assert.ok(events(h.dir).some((e) => e.event === "request" && e.spawn === 0));
});

test("request: with no running sidecar there is nothing to ask", async () => {
  const h = harness([{}]);
  await assert.rejects(h.mgr.request("/companies?q=X"), SidecarUnavailable);
});

const REFRESH = "/companies/7/prices/refresh";
const UPSTOX = "upstox.token-for-one-request";

test("only a price refresh is a POST with the Upstox token; every GET stays as it was", async (t) => {
  const h = harness([{}]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await h.mgr.request("/companies/7/held");
  await h.mgr.request(REFRESH, { method: "POST", upstoxToken: UPSTOX });
  await h.mgr.request("/companies/7/report");
  await h.mgr.request("/benchmarks/nifty-oil-and-gas/prices/refresh", { method: "POST", upstoxToken: UPSTOX });
  const asked = events(h.dir).filter((e) => e.event === "request").map(({ path, method, upstox }) => [method, path, upstox]);
  assert.deepEqual(asked, [["GET", "/companies/7/held", null], ["POST", REFRESH, UPSTOX], ["GET", "/companies/7/report", null], ["POST", "/benchmarks/nifty-oil-and-gas/prices/refresh", UPSTOX]]);
  for (const path of ["/companies/7/report", "/shutdown", "/benchmarks//prices/refresh", "/benchmarks/../prices/refresh", "/benchmarks/nifty-50", "/companies/0/prices/refresh", `${REFRESH}?x=1`, `/companies/7/../7/prices/refresh`]) {
    await assert.rejects(h.mgr.request(path, { method: "POST", upstoxToken: UPSTOX }), /only a price refresh/);
  }
  assert.equal(events(h.dir).filter((e) => e.event === "request").length, 4);
  h.log.write(`printed ${UPSTOX} and ${h.starts()[0].token}`);
  assert.match(h.logText(), /printed <token> and <token>/, "sending the token is what hides it, and the sidecar's stays hidden");
});

test("starting the checks is the one plain POST, with no Upstox token; nothing else is", async (t) => {
  const h = harness([{}]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await h.mgr.post("/companies/7/checks/run");
  const asked = events(h.dir).filter((e) => e.event === "request").map(({ path, method, upstox }) => [method, path, upstox]);
  assert.deepEqual(asked, [["POST", "/companies/7/checks/run", null]]);
  for (const path of [REFRESH, "/shutdown", "/companies/7/checks", "/companies/0/checks/run", "/companies/7/checks/run?x=1"]) {
    await assert.rejects(h.mgr.post(path), /only starting the checks is a plain POST/);
  }
  assert.equal(events(h.dir).filter((e) => e.event === "request").length, 1);
});

test("the refresh alone has the longer limit, and covers the library's worst case", async (t) => {
  assert.equal(DEFAULT_TIMING.requestTimeoutMs, 30_000);
  assert.ok(DEFAULT_TIMING.refreshTimeoutMs >= 3 * (3_000 + 30_000) + 30_000);
  const h = harness([{ answerAfterMs: 400 }], { requestTimeoutMs: 150 });
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await assert.rejects(h.mgr.request("/companies/7/report"), { name: "TimeoutError" });
  assert.equal((await h.mgr.request(REFRESH, { method: "POST", upstoxToken: UPSTOX })).status, 200);
  h.mgr.timing.refreshTimeoutMs = 100;
  await assert.rejects(h.mgr.request(REFRESH, { method: "POST", upstoxToken: UPSTOX }), RefreshTimedOut);
});

test("a refresh cut off by the sidecar's end says so, and repeats nothing fetch said", async (t) => {
  const h = harness([{ answerAfterMs: 5000, crashAfterMs: 200 }, {}]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await assert.rejects(h.mgr.request(REFRESH, { method: "POST", upstoxToken: UPSTOX }), RefreshCut);
  // A value that cannot be a header: fetch's own error would quote it.
  await h.statusIs("running");
  const odd = await h.mgr.request(REFRESH, { method: "POST", upstoxToken: "odd\ntoken" }).catch((err) => err);
  assert.ok(odd instanceof RefreshCut);
  assert.doesNotMatch(`${odd.message} ${odd.stack} ${odd.cause}`, /odd/);
});

test("a failed start backs off 1x, 2x, 4x and gives up after the cap with the reason", async () => {
  const h = harness([{ ready: "exit" }]);
  await h.mgr.start();
  await h.statusIs("error");
  const state = h.mgr.state();
  assert.equal(state.restarts, 3);
  assert.match(state.lastError, /start failed: exited before its ready line \(code 3/);
  assert.equal(h.starts().length, 1 + FAST.maxRestarts);

  const restarting = h.changes.filter((s) => s.sidecar === "restarting").map((s) => s.restarts);
  assert.deepEqual([...new Set(restarting)], [1, 2, 3]);
  const delays = [...h.logText().matchAll(/restart (\d) of 3 in (\d+) ms/g)].map((m) => Number(m[2]));
  assert.deepEqual(delays, [50, 100, 200]);
  assert.match(h.logText(), /gave up after 3 restarts/);
  assert.match(h.logText(), /stderr: fake: failing before the ready line/);
});

test("a sidecar that never sends its ready line is a failed start, and is killed", async (t) => {
  const h = harness([{ ready: "none" }, {}], { handshakeTimeoutMs: 200 });
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await h.statusIs("running");
  assert.equal(h.mgr.state().restarts, 1);
  assert.match(h.logText(), /crash: start failed: no ready line within 200 ms/);
  assert.ok(!alive(h.starts()[0].pid));
});

test("health failures in a row restart the sidecar, killing the sick one", async (t) => {
  // /health answers twice (the startup check and one watch tick), then fails.
  const h = harness([{ healthOkFor: 2 }, {}]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await waitFor(() => h.starts().length === 2 && h.mgr.state().sidecar === "running", 5000, "the restart");
  assert.equal(h.mgr.state().restarts, 1);
  assert.match(h.logText(), /health check failed \(1 of 3\)[\s\S]*\(2 of 3\)[\s\S]*\(3 of 3\)/);
  assert.match(h.logText(), /crash: \/health failed 3 times in a row/);
  assert.match(h.logText(), /restart 1 of 3 in 50 ms/);
  assert.ok(!alive(h.starts()[0].pid));
});

test("the restart count resets only after a healthy spell", async (t) => {
  const h = harness([{ crashAfterMs: 120 }, {}], { healthyResetMs: 300 });
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await waitFor(() => h.starts().length === 2 && h.mgr.state().sidecar === "running", 5000, "the restart");
  assert.equal(h.mgr.state().restarts, 1);
  await waitFor(() => h.mgr.state().restarts === 0, 2000, "the reset");
  assert.match(h.logText(), /healthy for 300 ms: restart count reset/);
});

test("a sidecar that crashes soon after every start still reaches the cap", async () => {
  // Each start succeeds, but none runs for the healthy spell, so the count never resets.
  const h = harness([{ crashAfterMs: 80 }], { healthyResetMs: 10_000 });
  await h.mgr.start();
  await h.statusIs("error", 8000);
  assert.equal(h.starts().length, 1 + FAST.maxRestarts);
  assert.match(h.mgr.state().lastError, /exited while running \(code 9/);
});

test("start after giving up is the user's retry: the count starts again", async (t) => {
  const h = harness([{ ready: "exit" }, { ready: "exit" }, { ready: "exit" }, { ready: "exit" }, {}]);
  t.after(() => h.mgr.stop());
  await h.mgr.start();
  await h.statusIs("error");
  await h.mgr.start();
  assert.equal(h.mgr.state().sidecar, "running");
  assert.equal(h.mgr.state().restarts, 0);
  assert.equal(h.mgr.state().lastError, null);
});

test("shutdown: POST /shutdown with the token is enough for a well-behaved sidecar", async () => {
  const h = harness([{}]);
  await h.mgr.start();
  const pid = h.starts()[0].pid;
  await h.mgr.stop();
  assert.equal(h.mgr.state().sidecar, "stopped");
  const seen = events(h.dir).map((e) => e.event);
  assert.ok(seen.includes("shutdown"));
  assert.ok(!seen.includes("sigterm"));
  assert.ok(!alive(pid));
  assert.match(h.logText(), /shutdown: POST \/shutdown sent/);
  assert.doesNotMatch(h.logText(), /crash:/, "an exit during stop is not a crash");
  assert.equal(h.starts().length, 1);
});

test("shutdown: a sidecar that ignores /shutdown gets SIGTERM", async () => {
  const h = harness([{ onShutdown: "ignore" }]);
  await h.mgr.start();
  const pid = h.starts()[0].pid;
  await h.mgr.stop();
  const seen = events(h.dir).map((e) => e.event);
  assert.deepEqual(seen.filter((e) => e === "shutdown" || e === "sigterm"), ["shutdown", "sigterm"]);
  assert.match(h.logText(), /still running, sending SIGTERM/);
  assert.doesNotMatch(h.logText(), /SIGKILL/);
  assert.ok(!alive(pid));
});

test("shutdown: one that ignores SIGTERM too gets SIGKILL", async () => {
  const h = harness([{ onShutdown: "ignore", onSigterm: "ignore" }]);
  await h.mgr.start();
  const pid = h.starts()[0].pid;
  await h.mgr.stop();
  assert.match(h.logText(), /sending SIGTERM[\s\S]*sending SIGKILL/);
  assert.ok(!alive(pid));
  assert.equal(h.mgr.state().sidecar, "stopped");
});

test("stop while a restart is waiting: no further spawn", async () => {
  const h = harness([{ ready: "exit" }], { initialBackoffMs: 300 });
  await h.mgr.start();
  await h.statusIs("restarting");
  await h.mgr.stop();
  await new Promise((r) => setTimeout(r, 500));
  assert.equal(h.starts().length, 1);
  assert.equal(h.mgr.state().sidecar, "stopped");
});

test("a command that cannot be spawned is a failed start, in words", async () => {
  const h = harness([{}], { maxRestarts: 1 }, "/nonexistent/python3");
  await h.mgr.start();
  await h.statusIs("error");
  assert.match(h.mgr.state().lastError, /ENOENT/);
});
