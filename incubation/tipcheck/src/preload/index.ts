// The renderer's whole reach: `window.tipcheck`, seven calls over IPC, all reads but the retry.
// No port, no token and no HTTP pass through here - main asks the sidecar.
import { contextBridge, ipcRenderer } from "electron";
import { CHANNELS, type AppState, type Bridge } from "../shared/api.js";

const bridge: Bridge = {
  state: () => ipcRenderer.invoke(CHANNELS.state),
  onState: (fn: (state: AppState) => void) => {
    ipcRenderer.on(CHANNELS.stateChanged, (_e, state: AppState) => fn(state));
  },
  findCompanies: (text: string) => ipcRenderer.invoke(CHANNELS.findCompanies, text),
  report: (companyId: number) => ipcRenderer.invoke(CHANNELS.report, companyId),
  history: (companyId: number, checkId: string) => ipcRenderer.invoke(CHANNELS.history, companyId, checkId),
  restartSidecar: () => ipcRenderer.invoke(CHANNELS.restart),
  logs: () => ipcRenderer.invoke(CHANNELS.logs),
};

contextBridge.exposeInMainWorld("tipcheck", bridge);
