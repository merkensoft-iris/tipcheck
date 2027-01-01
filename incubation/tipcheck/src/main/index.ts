// TipCheck's main process: the only privileged process. It owns the Python sidecar (SidecarManager),
// holds the sidecar's per-launch token, and answers the renderer's calls over IPC by asking the
// sidecar itself - the renderer never talks HTTP and never sees the port or the token.
//
//   npm run dev     a checkout: the dev launch mode (the repository's .venv, TIPCHECK_PYTHON or python3)
//   npm start       the same, from a production build
//   npm run dist    a packaged app (electron-builder): the embedded or the PyInstaller sidecar
//
// TIPCHECK_USER_DATA moves the user-data directory (the store and the log) for a development run.
//
// Main also runs the Upstox sign-in (upstox/session.ts): the app's keys and the access token stay
// here and in the OS keychain (safeStorage); the renderer is told only whether and as whom it is
// signed in, and the sidecar gets the token only in the header of a price refresh (pull.ts).

import { existsSync, mkdirSync, readdirSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { app, BrowserWindow, dialog, ipcMain, nativeTheme, safeStorage, shell, type IpcMainInvokeEvent } from "electron";
import { CHANNELS, type AppState, type UpstoxState } from "../shared/api.js";
import { makeHandlers } from "./bridge.js";
import { makeExportHandler } from "./export.js";
import { appPaths } from "./paths.js";
import { makePullHandler } from "./pull.js";
import { latestSeedPack, resolveLaunch, sidecarEnv } from "./sidecar/launch.js";
import { SidecarLog } from "./sidecar/log.js";
import { SidecarManager, type FetchLike } from "./sidecar/manager.js";
import { followTheme, windowColour } from "./theme.js";
import { makeUpstoxHandlers } from "./upstox/handlers.js";
import type { UpstoxFetch } from "./upstox/oauth.js";
import { UpstoxSession } from "./upstox/session.js";
import { Vault } from "./upstox/vault.js";

app.setName("TipCheck");
if (process.env.TIPCHECK_USER_DATA) app.setPath("userData", resolve(process.env.TIPCHECK_USER_DATA));
// One TipCheck at a time: two sidecars over one store file would only contend for it. A second
// launch focuses the first and quits without starting anything.
const primary = app.requestSingleInstanceLock();
if (!primary) app.quit();

const paths = appPaths({
  userData: app.getPath("userData"),
  packaged: app.isPackaged,
  resourcesPath: process.resourcesPath,
  appPath: app.getAppPath(),
});
mkdirSync(paths.userData, { recursive: true, mode: 0o700 });

let win: BrowserWindow | null = null;
const send = (state: AppState) => {
  if (win && !win.isDestroyed()) win.webContents.send(CHANNELS.stateChanged, state);
};

const log = new SidecarLog(paths.log);
const sidecar = new SidecarManager({
  fetch: fetch as unknown as FetchLike,
  log,
  onChange: send,
  spawnSpec: (token) => {
    const seed = latestSeedPack(paths.seedRoot, (dir) => (existsSync(dir) ? readdirSync(dir) : []));
    const launch = resolveLaunch(
      {
        packaged: app.isPackaged,
        resourcesPath: process.resourcesPath,
        repoRoot: paths.repoRoot,
        platform: process.platform,
        env: process.env,
        exists: existsSync,
      },
      { db: paths.db, seed: seed ?? join(paths.seedRoot, "(no seed pack)") },
    );
    log.write(`launch mode: ${launch.mode}`);
    return { command: launch.command, args: launch.args, cwd: launch.cwd, env: sidecarEnv(process.env, token) };
  },
});

const handlers = makeHandlers(sidecar);
const fromOurWindow = (e: IpcMainInvokeEvent) => win !== null && !win.isDestroyed() && e.sender === win.webContents;
const refusedSender = { ok: false, error: "refused", reason: "not TipCheck's window" } as const;

ipcMain.handle(CHANNELS.state, (e) => (fromOurWindow(e) ? handlers.state() : null));
ipcMain.handle(CHANNELS.findCompanies, (e, text: unknown) => (fromOurWindow(e) ? handlers.findCompanies(text) : refusedSender));
ipcMain.handle(CHANNELS.report, (e, id: unknown) => (fromOurWindow(e) ? handlers.report(id) : refusedSender));
ipcMain.handle(CHANNELS.history, (e, id: unknown, check: unknown) =>
  fromOurWindow(e) ? handlers.history(id, check) : refusedSender,
);
ipcMain.handle(CHANNELS.held, (e, id: unknown) => (fromOurWindow(e) ? handlers.held(id) : refusedSender));
ipcMain.handle(CHANNELS.checks, (e, id: unknown) => (fromOurWindow(e) ? handlers.checks(id) : refusedSender));
ipcMain.handle(CHANNELS.runChecks, (e, id: unknown) => (fromOurWindow(e) ? handlers.runChecks(id) : refusedSender));
ipcMain.handle(CHANNELS.restart, (e) => (fromOurWindow(e) ? handlers.restart() : null));
ipcMain.handle(CHANNELS.logs, (e) => (fromOurWindow(e) ? log.lines() : []));

const upstox = new UpstoxSession({
  vault: new Vault(paths.credentials, safeStorage, process.platform),
  fetch: fetch as unknown as UpstoxFetch,
  openExternal: (url) => shell.openExternal(url),
  packaged: app.isPackaged,
  env: process.env,
  onChange: (state: UpstoxState) => {
    if (win && !win.isDestroyed()) win.webContents.send(CHANNELS.upstoxStateChanged, state);
  },
});
for (const [channel, handle] of Object.entries(makeUpstoxHandlers(upstox))) {
  ipcMain.handle(channel, (e, ...args: unknown[]) =>
    fromOurWindow(e) ? (handle as (...a: unknown[]) => unknown)(...args) : refusedSender,
  );
}

const pullPrices = makePullHandler(sidecar, upstox);
ipcMain.handle(CHANNELS.pullPrices, (e, id: unknown) => (fromOurWindow(e) ? pullPrices(id) : refusedSender));

const exportCheck = makeExportHandler({
  choose: async (name) => {
    if (!win || win.isDestroyed()) return null;
    const chosen = await dialog.showSaveDialog(win, {
      title: "Export a check",
      defaultPath: name,
      filters: [{ name: "Web page", extensions: ["html"] }],
      properties: ["showOverwriteConfirmation"],
    });
    return chosen.canceled || !chosen.filePath ? null : chosen.filePath;
  },
  write: (path, text) => writeFile(path, text, "utf8"),
  clean: (text) => log.clean(text),
});
ipcMain.handle(CHANNELS.exportCheck, (e, company: unknown, html: unknown) => (fromOurWindow(e) ? exportCheck(company, html) : refusedSender));

followTheme(nativeTheme, () => win);

function createWindow(): void {
  win = new BrowserWindow({
    width: 1180,
    height: 880,
    minWidth: 760,
    minHeight: 560,
    title: "TipCheck",
    backgroundColor: windowColour(nativeTheme),
    webPreferences: {
      preload: join(__dirname, "../preload/index.js"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
    },
  });
  // The window shows TipCheck's own page and nothing else: a link opens in the user's browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https:\/\//.test(url)) void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e) => e.preventDefault());
  win.on("closed", () => (win = null));
  if (process.env.ELECTRON_RENDERER_URL) void win.loadURL(process.env.ELECTRON_RENDERER_URL);
  else void win.loadFile(join(__dirname, "../renderer/index.html"));
}

app.on("second-instance", () => {
  if (win) {
    if (win.isMinimized()) win.restore();
    win.focus();
  }
});

app.whenReady().then(() => {
  if (!primary) return;
  createWindow();
  void sidecar.start();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

// Quitting waits for the sidecar's clean shutdown (POST /shutdown, then SIGTERM, then SIGKILL).
let stopped = false;
app.on("before-quit", (e) => {
  if (stopped) return;
  e.preventDefault();
  void Promise.allSettled([upstox.dispose(), sidecar.stop()]).finally(() => {
    stopped = true;
    app.quit();
  });
});
