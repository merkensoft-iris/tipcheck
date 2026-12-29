// Where TipCheck keeps things. The store and the sidecar's log live under Electron's user-data
// directory (or TIPCHECK_USER_DATA, for a development run), never inside the app bundle; the seed
// pack is read from the bundle's resources, or from the checkout's seed/ in development.

import { join, resolve } from "node:path";

export interface AppPaths {
  userData: string;
  db: string;
  log: string;
  /** The Upstox keys and token, sealed by the OS keychain (upstox/vault.ts). Never handed to the sidecar. */
  credentials: string;
  seedRoot: string;
  repoRoot: string;
}

export interface PathContext {
  /** app.getPath("userData"), or the TIPCHECK_USER_DATA override. */
  userData: string;
  packaged: boolean;
  resourcesPath: string;
  /** app.getAppPath(): incubation/tipcheck in a checkout. */
  appPath: string;
}

export function appPaths(ctx: PathContext): AppPaths {
  const repoRoot = resolve(ctx.appPath, "..", "..");
  return {
    userData: ctx.userData,
    db: join(ctx.userData, "tipcheck.sqlite"),
    log: join(ctx.userData, "logs", "sidecar.log"),
    credentials: join(ctx.userData, "credentials"),
    seedRoot: ctx.packaged ? join(ctx.resourcesPath, "seed") : join(repoRoot, "seed"),
    repoRoot,
  };
}
