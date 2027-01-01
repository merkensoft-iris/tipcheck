// The SidecarManager: main's one owner of the Python sidecar (iris's pattern, docs in ../../../README.md).
//
//   start     a fresh 32-byte token per spawn, handed over in the environment; spawn; read the ready
//             line for the port; poll /health until it answers; then running
//   watch     /health every healthIntervalMs; healthFailuresToRestart failures in a row, or the
//             process exiting by itself, is a crash
//   restart   on a crash or a failed start: back off initialBackoffMs x 2^(n-1) and try again, at most
//             maxRestarts times, then status `error` until the user asks for a retry. The count goes
//             back to 0 only after healthyResetMs of running without a failure - a sidecar that dies
//             every minute keeps backing off instead of restarting forever
//   stop      POST /shutdown with the token; wait; SIGTERM; wait; SIGKILL. An exit during stop is not
//             a crash
//
// Nothing here imports Electron: the fetch, the spawn, the token source and the timings are injected,
// so tests drive it against a fake sidecar process with millisecond timings.

import { spawn as nodeSpawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import type { AppState, SidecarStatus, StoreHealth } from "../../shared/api.js";
import { LineSplitter, parseReadyLine } from "./handshake.js";
import type { SidecarLog } from "./log.js";

export const TOKEN_HEADER = "X-Sidecar-Token";
export const UPSTOX_TOKEN_HEADER = "X-Upstox-Token";

/** The one kind of path that is a POST, takes the Upstox token and may take minutes: a price refresh, of a company or a benchmark. */
const REFRESH_PATH = /^\/(?:companies\/[1-9]\d{0,8}|benchmarks\/[a-z0-9]+(?:-[a-z0-9]+){0,5})\/prices\/refresh$/;
/** The one other POST: starting the checks for a company, which the sidecar answers at once. */
const RUN_CHECKS_PATH = /^\/companies\/[1-9]\d{0,8}\/checks\/run$/;

export interface FetchResponse {
  ok: boolean;
  status: number;
  json(): Promise<unknown>;
}
export type FetchLike = (
  url: string,
  init?: { method?: string; headers?: Record<string, string>; signal?: AbortSignal },
) => Promise<FetchResponse>;

export interface Timing {
  handshakeTimeoutMs: number;
  startupHealthAttempts: number;
  startupHealthIntervalMs: number;
  healthIntervalMs: number;
  healthTimeoutMs: number;
  healthFailuresToRestart: number;
  initialBackoffMs: number;
  maxRestarts: number;
  healthyResetMs: number;
  requestTimeoutMs: number;
  refreshTimeoutMs: number;
  shutdownRequestMs: number;
  exitWaitMs: number;
}

export const DEFAULT_TIMING: Timing = {
  handshakeTimeoutMs: 30_000,
  startupHealthAttempts: 40,
  startupHealthIntervalMs: 250,
  healthIntervalMs: 10_000,
  healthTimeoutMs: 5_000,
  healthFailuresToRestart: 3,
  initialBackoffMs: 1_000,
  maxRestarts: 5,
  healthyResetMs: 120_000,
  requestTimeoutMs: 30_000,
  // The price refresh alone. The most libraries/upstoxday does for one instrument today:
  //   3 requests (the overlap, then a whole history in two decade-long pieces),
  //   each paced 3 s after the one before and given 30 s to answer:  3 x (3 + 30) =  99 s
  //   one wait for the store's write lock (its busy_timeout):                        30 s
  //   writing the bars, and a request or two of another refresh in the pacer's queue: 21 s
  // A history from 2013 needs a third piece from 2033, which is one more 33 s.
  refreshTimeoutMs: 150_000,
  shutdownRequestMs: 3_000,
  exitWaitMs: 2_000,
};

export interface SpawnSpec {
  command: string;
  args: string[];
  cwd: string;
  env: NodeJS.ProcessEnv;
}

export interface ManagerOptions {
  /** What to run, given this spawn's token. Called once per spawn, so a fresh token each time. */
  spawnSpec: (token: string) => SpawnSpec;
  fetch: FetchLike;
  log: SidecarLog;
  timing?: Partial<Timing>;
  spawn?: typeof nodeSpawn;
  newToken?: () => string;
  onChange?: (state: AppState) => void;
}

/** Thrown by `request` when there is no running sidecar to ask. */
export class SidecarUnavailable extends Error {
  constructor(readonly status: SidecarStatus) {
    super(`the sidecar is ${status}`);
  }
}

/** Thrown by a price refresh that reached its limit. The sidecar may still be finishing it. */
export class RefreshTimedOut extends Error {
  constructor(readonly limitMs: number) {
    super(`no answer within ${Math.round(limitMs / 1000)} s`);
  }
}

/** Thrown by a price refresh whose connection broke: the sidecar stopped, or was stopped, under it. */
export class RefreshCut extends Error {
  constructor() {
    super("the connection to the sidecar was lost");
  }
}

export class SidecarManager {
  readonly timing: Timing;
  private child: ChildProcess | null = null;
  private readonly exits = new WeakMap<ChildProcess, Promise<void>>();
  private stopInFlight: Promise<void> | null = null;
  private port: number | null = null;
  private token = "";
  private status: SidecarStatus = "stopped";
  private restarts = 0;
  private lastError: string | null = null;
  private store: StoreHealth | null = null;
  private generation = 0;
  private stopping = false;
  private healthTimer: ReturnType<typeof setInterval> | null = null;
  private healthyTimer: ReturnType<typeof setTimeout> | null = null;
  private restartTimer: ReturnType<typeof setTimeout> | null = null;
  private healthFailures = 0;
  private healthInFlight = false;
  private readonly spawnFn: typeof nodeSpawn;
  private readonly newToken: () => string;

  constructor(private readonly opts: ManagerOptions) {
    this.timing = { ...DEFAULT_TIMING, ...opts.timing };
    this.spawnFn = opts.spawn ?? nodeSpawn;
    this.newToken = opts.newToken ?? (() => randomBytes(32).toString("hex"));
  }

  // --- the public surface -------------------------------------------------------------------

  state(): AppState {
    return {
      sidecar: this.status,
      restarts: this.restarts,
      maxRestarts: this.timing.maxRestarts,
      lastError: this.lastError,
      store: this.store,
    };
  }

  /** Start the sidecar, or retry one that gave up. A no-op while one is starting or running. */
  async start(): Promise<void> {
    if (this.stopInFlight) await this.stopInFlight;
    if (this.status === "running" || this.status === "starting" || this.status === "restarting") return;
    this.stopping = false;
    this.restarts = 0;
    await this.attempt();
  }

  /**
   * Ask the running sidecar for `path`, with its token. The renderer never calls this; main does.
   * A plain call is a GET. Only a price refresh may be a POST, and only it carries the
   * Upstox token, in a header of that one request; it has a time limit of its own.
   */
  async request(path: string, refresh?: { method: "POST"; upstoxToken: string }): Promise<{ status: number; body: unknown }> {
    if (refresh && !REFRESH_PATH.test(path)) throw new Error("only a price refresh takes the Upstox token");
    if (this.status !== "running" || this.port === null) throw new SidecarUnavailable(this.status);
    if (refresh) return this.requestRefresh(path, refresh.upstoxToken);
    const resp = await this.opts.fetch(`http://127.0.0.1:${this.port}${path}`, {
      headers: { [TOKEN_HEADER]: this.token },
      signal: AbortSignal.timeout(this.timing.requestTimeoutMs),
    });
    return { status: resp.status, body: await resp.json() };
  }

  /** Start the checks for a company: a POST with no Upstox token, answered before the run ends. */
  async post(path: string): Promise<{ status: number; body: unknown }> {
    if (!RUN_CHECKS_PATH.test(path)) throw new Error("only starting the checks is a plain POST");
    if (this.status !== "running" || this.port === null) throw new SidecarUnavailable(this.status);
    const resp = await this.opts.fetch(`http://127.0.0.1:${this.port}${path}`, {
      method: "POST",
      headers: { [TOKEN_HEADER]: this.token },
      signal: AbortSignal.timeout(this.timing.requestTimeoutMs),
    });
    return { status: resp.status, body: await resp.json() };
  }

  private async requestRefresh(path: string, upstoxToken: string): Promise<{ status: number; body: unknown }> {
    this.opts.log.redact(upstoxToken);
    const limit = AbortSignal.timeout(this.timing.refreshTimeoutMs);
    try {
      const resp = await this.opts.fetch(`http://127.0.0.1:${this.port}${path}`, {
        method: "POST",
        headers: { [TOKEN_HEADER]: this.token, [UPSTOX_TOKEN_HEADER]: upstoxToken },
        signal: limit,
      });
      return { status: resp.status, body: await resp.json() };
    } catch {
      // What fetch threw is dropped, not wrapped: its text can quote a header's value.
      throw limit.aborted ? new RefreshTimedOut(this.timing.refreshTimeoutMs) : new RefreshCut();
    }
  }

  stop(): Promise<void> {
    this.stopInFlight ??= this.shutdown().finally(() => (this.stopInFlight = null));
    return this.stopInFlight;
  }

  private async shutdown(): Promise<void> {
    this.stopping = true;
    this.generation++;
    this.clearTimers();
    const child = this.child;
    if (!child || !this.alive(child)) {
      this.child = null;
      this.port = null;
      this.set({ status: "stopped" });
      return;
    }
    this.set({ status: "stopping" });
    const log = (line: string) => this.opts.log.write(`shutdown: ${line}`);
    if (this.port !== null) {
      try {
        await this.opts.fetch(`http://127.0.0.1:${this.port}/shutdown`, {
          method: "POST",
          headers: { [TOKEN_HEADER]: this.token },
          signal: AbortSignal.timeout(this.timing.shutdownRequestMs),
        });
        log("POST /shutdown sent");
      } catch (err) {
        log(`POST /shutdown failed: ${describe(err)}`);
      }
    }
    if (!(await this.waitExit(child))) {
      log("still running, sending SIGTERM");
      child.kill("SIGTERM");
      if (!(await this.waitExit(child))) {
        log("still running, sending SIGKILL");
        child.kill("SIGKILL");
        await this.waitExit(child);
      }
    }
    child.stdin?.destroy();
    this.child = null;
    this.port = null;
    this.set({ status: "stopped" });
  }

  // --- one attempt: spawn, handshake, first health ---------------------------------------------

  private async attempt(): Promise<void> {
    this.restartTimer = null;
    const gen = ++this.generation;
    this.set({ status: "starting" });
    try {
      await this.spawnAndHandshake(gen);
      await this.waitFirstHealth(gen);
    } catch (err) {
      if (gen === this.generation && !this.stopping) await this.crashed(`start failed: ${describe(err)}`);
      return;
    }
    if (gen !== this.generation || this.stopping) return;
    this.set({ status: "running", lastError: null });
    this.startWatching(gen);
  }

  private spawnAndHandshake(gen: number): Promise<void> {
    this.token = this.newToken();
    this.opts.log.redact(this.token);
    const spec = this.opts.spawnSpec(this.token);
    this.opts.log.write(`spawn: ${spec.command} ${spec.args.join(" ")} (cwd ${spec.cwd})`);
    return new Promise<void>((resolve, reject) => {
      let settled = false;
      const settle = (err?: Error) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        if (err) reject(err);
        else resolve();
      };
      const timer = setTimeout(
        () => settle(new Error(`no ready line within ${this.timing.handshakeTimeoutMs} ms`)),
        this.timing.handshakeTimeoutMs,
      );

      let child: ChildProcess;
      try {
        child = this.spawnFn(spec.command, spec.args, {
          cwd: spec.cwd,
          env: spec.env,
          stdio: ["pipe", "pipe", "pipe"],
          windowsHide: true,
        });
      } catch (err) {
        settle(err instanceof Error ? err : new Error(String(err)));
        return;
      }
      this.child = child;
      this.port = null;
      this.exits.set(child, new Promise<void>((done) => child.once("exit", () => done())));
      // The sidecar watches its stdin and exits when it closes: if this process dies without a
      // shutdown, the operating system closes the pipe and the sidecar goes with it.
      child.stdin?.on("error", () => undefined);

      const clean = (text: string) => this.opts.log.clean(text);
      const out = new LineSplitter(clean);
      child.stdout?.setEncoding("utf8");
      child.stdout?.on("data", (chunk: string) => {
        for (const line of out.push(chunk)) {
          this.opts.log.write(`stdout: ${line}`);
          const port = settled ? null : parseReadyLine(line);
          if (port !== null && gen === this.generation) {
            this.port = port;
            this.opts.log.write(`ready on 127.0.0.1:${port}`);
            settle();
          }
        }
      });
      const err = new LineSplitter(clean);
      child.stderr?.setEncoding("utf8");
      child.stderr?.on("data", (chunk: string) => {
        for (const line of err.push(chunk)) this.opts.log.write(`stderr: ${line}`);
      });
      child.on("error", (e) => {
        this.opts.log.write(`process error: ${e.message}`);
        settle(e);
      });
      child.on("exit", (code, signal) => {
        this.opts.log.write(`exit: code=${code} signal=${signal}`);
        settle(new Error(`exited before its ready line (code ${code}, signal ${signal})`));
        if (gen === this.generation && this.status === "running" && !this.stopping) {
          void this.crashed(`exited while running (code ${code}, signal ${signal})`);
        }
      });
    });
  }

  private async waitFirstHealth(gen: number): Promise<void> {
    for (let i = 0; i < this.timing.startupHealthAttempts; i++) {
      if (gen !== this.generation) return;
      if (this.child && !this.alive(this.child)) throw new Error("exited before /health answered");
      if (await this.checkHealth(this.timing.startupHealthIntervalMs * 4)) return;
      await sleep(this.timing.startupHealthIntervalMs);
    }
    throw new Error(`/health did not answer after ${this.timing.startupHealthAttempts} tries`);
  }

  // --- running: the health watch, and the reset of the restart count ---------------------------

  private startWatching(gen: number): void {
    this.clearTimers();
    this.healthFailures = 0;
    this.healthyTimer = setTimeout(() => {
      if (gen !== this.generation || this.restarts === 0) return;
      this.opts.log.write(`healthy for ${this.timing.healthyResetMs} ms: restart count reset`);
      this.set({ restarts: 0 });
    }, this.timing.healthyResetMs);
    this.healthTimer = setInterval(() => void this.watchTick(gen), this.timing.healthIntervalMs);
  }

  private async watchTick(gen: number): Promise<void> {
    if (this.healthInFlight || gen !== this.generation || this.status !== "running") return;
    this.healthInFlight = true;
    try {
      const ok = await this.checkHealth(this.timing.healthTimeoutMs);
      if (gen !== this.generation || this.status !== "running") return;
      if (ok) {
        this.healthFailures = 0;
        return;
      }
      this.healthFailures++;
      this.opts.log.write(`health check failed (${this.healthFailures} of ${this.timing.healthFailuresToRestart})`);
      if (this.healthFailures >= this.timing.healthFailuresToRestart) {
        await this.crashed(`/health failed ${this.healthFailures} times in a row`);
      }
    } finally {
      this.healthInFlight = false;
    }
  }

  /** One /health call; true when it answered 200, and the store block it carried is kept. */
  private async checkHealth(timeoutMs: number): Promise<boolean> {
    if (this.port === null) return false;
    try {
      const resp = await this.opts.fetch(`http://127.0.0.1:${this.port}/health`, {
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!resp.ok) return false;
      const body = (await resp.json()) as { store?: StoreHealth };
      if (body.store && JSON.stringify(body.store) !== JSON.stringify(this.store)) this.set({ store: body.store });
      return true;
    } catch {
      return false;
    }
  }

  // --- a crash: kill what is left, then back off or give up ------------------------------------

  private async crashed(reason: string): Promise<void> {
    this.opts.log.write(`crash: ${reason}`);
    this.generation++;
    this.clearTimers();
    const child = this.child;
    this.child = null;
    this.port = null;
    if (child && this.alive(child)) {
      child.kill("SIGKILL");
      await this.waitExit(child);
    }
    if (this.stopping) return;
    if (this.restarts >= this.timing.maxRestarts) {
      this.opts.log.write(`gave up after ${this.restarts} restarts`);
      this.set({ status: "error", lastError: reason });
      return;
    }
    const restarts = this.restarts + 1;
    const delay = this.timing.initialBackoffMs * 2 ** (restarts - 1);
    this.opts.log.write(`restart ${restarts} of ${this.timing.maxRestarts} in ${delay} ms`);
    this.set({ status: "restarting", restarts, lastError: reason });
    this.restartTimer = setTimeout(() => void this.attempt(), delay);
  }

  // --- helpers ------------------------------------------------------------------------------

  private alive(child: ChildProcess): boolean {
    return child.exitCode === null && child.signalCode === null;
  }

  /** Wait up to exitWaitMs for `child` to exit; true if it did. */
  private async waitExit(child: ChildProcess): Promise<boolean> {
    if (!this.alive(child)) return true;
    const exited = this.exits.get(child) ?? new Promise<void>((d) => child.once("exit", () => d()));
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<void>((d) => (timer = setTimeout(d, this.timing.exitWaitMs)));
    await Promise.race([exited, timeout]);
    clearTimeout(timer);
    return !this.alive(child);
  }

  private clearTimers(): void {
    if (this.healthTimer) clearInterval(this.healthTimer);
    if (this.healthyTimer) clearTimeout(this.healthyTimer);
    if (this.restartTimer) clearTimeout(this.restartTimer);
    this.healthTimer = this.healthyTimer = this.restartTimer = null;
  }

  private set(change: Partial<{ status: SidecarStatus; restarts: number; lastError: string | null; store: StoreHealth | null }>): void {
    const before = JSON.stringify(this.state());
    if (change.status !== undefined && change.status !== this.status) {
      this.opts.log.write(`status: ${this.status} -> ${change.status}`);
      this.status = change.status;
    }
    if (change.restarts !== undefined) this.restarts = change.restarts;
    if (change.lastError !== undefined) this.lastError = change.lastError;
    if (change.store !== undefined) this.store = change.store;
    if (JSON.stringify(this.state()) !== before) this.opts.onChange?.(this.state());
  }
}

function describe(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
