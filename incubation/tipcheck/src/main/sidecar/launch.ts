// Which sidecar to start, and how: the three launch modes, tried in order (iris's resolver).
//
//   1. embedded    a packaged app with an embedded Python: resources/sidecar/python/ runs
//                  resources/sidecar/app/main.py, the sidecar and the store copied beside it
//   2. pyinstaller a packaged app with a PyInstaller --onedir build: resources/sidecar/tipcheck-sidecar/
//                  (--onedir rather than --onefile, because it starts without unpacking itself first)
//   3. dev         a checkout: the repository's .venv interpreter (or TIPCHECK_PYTHON, or python3) runs
//                  bin/tipcheck-sidecar, which puts libraries/ and sidecar/ on sys.path itself
//
// A packaged app never falls back to a development interpreter: a bundle with neither 1 nor 2 in it
// is a broken build, and saying so beats running whatever python3 the machine happens to have.
// Pure: every file-system question goes through `exists`, so the order is testable.

import { join } from "node:path";

export type LaunchMode = "embedded" | "pyinstaller" | "dev";

export interface Launch {
  mode: LaunchMode;
  command: string;
  args: string[];
  cwd: string;
}

export interface LaunchContext {
  packaged: boolean;
  /** process.resourcesPath in a packaged app. */
  resourcesPath: string;
  /** The repository root in a checkout (incubation/tipcheck/../..). */
  repoRoot: string;
  platform: NodeJS.Platform;
  env: NodeJS.ProcessEnv;
  exists: (path: string) => boolean;
}

/** The arguments every mode passes after its own entry. */
export interface SidecarArgs {
  db: string;
  seed: string;
}

export class NoSidecar extends Error {}

const exe = (platform: NodeJS.Platform, name: string) => (platform === "win32" ? `${name}.exe` : name);

export function resolveLaunch(ctx: LaunchContext, sidecar: SidecarArgs): Launch {
  const tail = ["--db", sidecar.db, "--seed", sidecar.seed, "--watch-stdin"];
  if (ctx.packaged) {
    const root = join(ctx.resourcesPath, "sidecar");
    const python =
      ctx.platform === "win32" ? join(root, "python", "python.exe") : join(root, "python", "bin", "python3");
    const entry = join(root, "app", "main.py");
    if (ctx.exists(python) && ctx.exists(entry)) {
      // -I: isolated, so no user site-packages and no PYTHON* variable reach the embedded interpreter.
      // -B: never write __pycache__ inside the app bundle.
      return { mode: "embedded", command: python, args: ["-I", "-B", entry, ...tail], cwd: join(root, "app") };
    }
    const frozenDir = join(root, "tipcheck-sidecar");
    const frozen = join(frozenDir, exe(ctx.platform, "tipcheck-sidecar"));
    if (ctx.exists(frozen)) {
      return { mode: "pyinstaller", command: frozen, args: tail, cwd: frozenDir };
    }
    throw new NoSidecar(`no sidecar in the app bundle: looked for ${python} with ${entry}, and for ${frozen}`);
  }

  const venv =
    ctx.platform === "win32" ? join(ctx.repoRoot, ".venv", "Scripts", "python.exe") : join(ctx.repoRoot, ".venv", "bin", "python");
  const command = ctx.env.TIPCHECK_PYTHON || (ctx.exists(venv) ? venv : ctx.platform === "win32" ? "python" : "python3");
  return { mode: "dev", command, args: ["-B", join(ctx.repoRoot, "bin", "tipcheck-sidecar"), ...tail], cwd: ctx.repoRoot };
}

/**
 * The environment the sidecar runs with. The token travels here rather than on the command line,
 * where any local user can read it from the process list. A user's PYTHONHOME/PYTHONPATH would point
 * the interpreter at a foreign stdlib, so every PYTHON* variable is dropped before the few it needs.
 * The Upstox app's keys, given in the environment for a development run, belong to main alone: every
 * TIPCHECK_UPSTOX_* variable is dropped too.
 */
export function sidecarEnv(base: NodeJS.ProcessEnv, token: string): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {};
  for (const [key, value] of Object.entries(base)) {
    const name = key.toUpperCase();
    if (!name.startsWith("PYTHON") && !name.startsWith("TIPCHECK_UPSTOX_") && key !== "TIPCHECK_SIDECAR_TOKEN") env[key] = value;
  }
  return {
    ...env,
    PYTHONIOENCODING: "utf-8",
    PYTHONNOUSERSITE: "1",
    PYTHONDONTWRITEBYTECODE: "1",
    PYTHONUNBUFFERED: "1",
    TIPCHECK_SIDECAR_TOKEN: token,
  };
}

/** The newest seed pack under `seedRoot`: its directories are named by version, which sort by date. */
export function latestSeedPack(seedRoot: string, list: (dir: string) => string[]): string | null {
  const packs = list(seedRoot)
    .filter((name) => /^\d{4}-\d{2}-v\d+$/.test(name))
    .sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
  const newest = packs.at(-1);
  return newest ? join(seedRoot, newest) : null;
}
