// Shared by the node:test files: where the test compile lands, and small waiting helpers.
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
export const REPO = join(ROOT, "..", "..");
export const OUT = join(ROOT, "out", "test");
export const FAKE = join(ROOT, "tests", "fixtures", "fake-sidecar.mjs");
export const load = (rel) => import(join(OUT, rel));

/** The Python the screen test runs the real sidecar with: TIPCHECK_PYTHON, the checkout's .venv, or python3. */
export const PYTHON = process.env.TIPCHECK_PYTHON || (existsSync(join(REPO, ".venv", "bin", "python")) ? join(REPO, ".venv", "bin", "python") : "python3");

export const tempDir = (prefix) => mkdtempSync(join(tmpdir(), `tipcheck-${prefix}-`));

/** safeStorage's stand-in: sealed bytes that do not contain the plain text. */
export const fakeSeal = (over = {}) => ({
  isEncryptionAvailable: () => true,
  encryptString: (s) => Buffer.concat([Buffer.from("SEALED:"), Buffer.from(s, "utf8").map((b) => b ^ 0x5a)]),
  decryptString: (b) => {
    if (b.subarray(0, 7).toString() !== "SEALED:") throw new Error("not sealed by this keychain");
    return Buffer.from(b.subarray(7).map((x) => x ^ 0x5a)).toString("utf8");
  },
  ...over,
});

/**
 * The development launch, pointed at the test-only entry (fixtures/sidecar_fake_upstox.py): the real
 * sidecar in a process that cannot reach past loopback, with a fake Upstox behind the refresh.
 */
export function withFakeUpstox(launch) {
  const entry = launch.args.findIndex((a) => a.endsWith("tipcheck-sidecar"));
  if (launch.mode !== "dev" || entry < 0) throw new Error("not the development launch");
  return { ...launch, args: launch.args.with(entry, join(ROOT, "tests", "fixtures", "sidecar_fake_upstox.py")) };
}

/** Poll `pred` until it is truthy, or fail after `ms`. */
export async function waitFor(pred, ms = 5000, what = "condition") {
  const deadline = Date.now() + ms;
  for (;;) {
    const value = await pred();
    if (value) return value;
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`);
    await new Promise((r) => setTimeout(r, 10));
  }
}

/** The fake sidecar's event log. */
export function events(dir) {
  const file = join(dir, "events.jsonl");
  if (!existsSync(file)) return [];
  return readFileSync(file, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l));
}
