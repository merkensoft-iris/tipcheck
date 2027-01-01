// The renderer's whole reach: `window.tipcheck`, twelve calls over IPC, all reads but the retry, the
// price pull and starting the checks, which name a company and nothing else, and the export, which
// hands main the finished file and never learns where it went; and
// `window.tipcheck.upstox` for the sign-in. No port, no token and no HTTP pass through here - main asks the sidecar, and main alone
// holds the Upstox keys and token.
import { contextBridge, ipcRenderer } from "electron";
import { CHANNELS, type AppState, type Bridge, type UpstoxKeysInput, type UpstoxState } from "../shared/api.js";

const bridge: Bridge = {
  state: () => ipcRenderer.invoke(CHANNELS.state),
  onState: (fn: (state: AppState) => void) => {
    ipcRenderer.on(CHANNELS.stateChanged, (_e, state: AppState) => fn(state));
  },
  findCompanies: (text: string) => ipcRenderer.invoke(CHANNELS.findCompanies, text),
  report: (companyId: number) => ipcRenderer.invoke(CHANNELS.report, companyId),
  history: (companyId: number, checkId: string) => ipcRenderer.invoke(CHANNELS.history, companyId, checkId),
  held: (companyId: number) => ipcRenderer.invoke(CHANNELS.held, companyId),
  pullPrices: (companyId: number) => ipcRenderer.invoke(CHANNELS.pullPrices, companyId),
  checks: (companyId: number) => ipcRenderer.invoke(CHANNELS.checks, companyId),
  runChecks: (companyId: number) => ipcRenderer.invoke(CHANNELS.runChecks, companyId),
  exportCheck: (company: string, html: string) => ipcRenderer.invoke(CHANNELS.exportCheck, company, html),
  restartSidecar: () => ipcRenderer.invoke(CHANNELS.restart),
  logs: () => ipcRenderer.invoke(CHANNELS.logs),
  upstox: {
    state: () => ipcRenderer.invoke(CHANNELS.upstoxState),
    onState: (fn: (state: UpstoxState) => void) => {
      ipcRenderer.on(CHANNELS.upstoxStateChanged, (_e, state: UpstoxState) => fn(state));
    },
    saveKeys: (keys: UpstoxKeysInput) => ipcRenderer.invoke(CHANNELS.upstoxSaveKeys, keys),
    forgetKeys: () => ipcRenderer.invoke(CHANNELS.upstoxForgetKeys),
    signIn: () => ipcRenderer.invoke(CHANNELS.upstoxSignIn),
    cancel: () => ipcRenderer.invoke(CHANNELS.upstoxCancel),
    signOut: () => ipcRenderer.invoke(CHANNELS.upstoxSignOut),
  },
};

contextBridge.exposeInMainWorld("tipcheck", bridge);
