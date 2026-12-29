// A fake sidecar process for the manager's tests: the real contract's shape (a ready line on stdout,
// /health open, X-Sidecar-Token on everything else, POST /shutdown) with a scripted misbehaviour per
// spawn. FAKE_DIR holds the spawn counter and events.jsonl, the log the tests read back; FAKE_PLAN is
// a JSON list of behaviours, one per spawn (the last repeats):
//
//   ready       "line" (default) | "split" (the line in two writes) | "none" (never) | "exit" (exit 3 first)
//   healthOkFor answer /health 200 this many times, then 500 (default: always 200)
//   crashAfterMs exit 9 on its own this long after the ready line
//   onShutdown  "exit" (default) | "ignore"
//   onSigterm   "exit" (default) | "ignore"
//   answerAfterMs answer everything but /health and /shutdown this late
import { appendFileSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { join } from "node:path";

const dir = process.env.FAKE_DIR;
const plan = JSON.parse(process.env.FAKE_PLAN ?? "[{}]");
const counter = join(dir, "spawns");
let spawn = 0;
try {
  spawn = Number(readFileSync(counter, "utf8"));
} catch {
  spawn = 0;
}
writeFileSync(counter, String(spawn + 1));
const how = { ready: "line", onShutdown: "exit", onSigterm: "exit", ...plan[Math.min(spawn, plan.length - 1)] };
const token = process.env.TIPCHECK_SIDECAR_TOKEN ?? "";
const record = (event, extra = {}) =>
  appendFileSync(join(dir, "events.jsonl"), JSON.stringify({ spawn, event, ...extra }) + "\n");

record("start", { pid: process.pid, token, argv: process.argv.slice(2), pythonpath: process.env.PYTHONPATH ?? null });
process.on("SIGTERM", () => {
  record("sigterm");
  if (how.onSigterm === "exit") process.exit(0);
});
process.stdin.resume();
process.stdin.on("end", () => {
  record("stdin-closed");
});

if (how.ready === "exit") {
  process.stderr.write("fake: failing before the ready line\n");
  process.exit(3);
}

let healthy = 0;
const server = createServer((req, res) => {
  const send = (status, body) => {
    res.writeHead(status, { "Content-Type": "application/json" });
    res.end(JSON.stringify(body));
  };
  if (req.url === "/health") {
    healthy++;
    record("health", { n: healthy });
    if (how.healthOkFor !== undefined && healthy > how.healthOkFor) return send(500, { status: "sick" });
    return send(200, { status: "ok", store: { state: "ready", reason: null, seed_version: "fake", built_from_seed: false, seconds: 0 } });
  }
  if (req.headers["x-sidecar-token"] !== token) return send(401, { error: "unauthorized" });
  if (req.url === "/shutdown" && req.method === "POST") {
    record("shutdown");
    send(200, { status: "shutting_down" });
    if (how.onShutdown === "exit") setTimeout(() => process.exit(0), 10);
    return;
  }
  record("request", { path: req.url, method: req.method, upstox: req.headers["x-upstox-token"] ?? null });
  setTimeout(() => send(200, { path: req.url }), how.answerAfterMs ?? 0);
});

server.listen(0, "127.0.0.1", () => {
  const { port } = server.address();
  process.stdout.write(`fake sidecar ${spawn} starting\n`);
  const line = JSON.stringify({ event: "ready", port });
  if (how.ready === "line") process.stdout.write(line + "\n");
  if (how.ready === "split") {
    process.stdout.write(line.slice(0, 9));
    setTimeout(() => process.stdout.write(line.slice(9) + "\nafter the ready line\n"), 30);
  }
  if (how.crashAfterMs !== undefined) setTimeout(() => process.exit(9), how.crashAfterMs);
});
