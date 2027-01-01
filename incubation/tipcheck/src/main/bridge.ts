// What main answers for the renderer: each preload call, its arguments checked here, turned into one
// request to the sidecar with the token main holds. The renderer gets data or an error in words,
// never a port, a token or a thrown exception. No Electron import, so the tests drive it directly.

import type { Answer, AppState, CardId, ChecksView, CheckProgress, Held, HistoryView, ReportView, Search } from "../shared/api.js";
import { SidecarUnavailable } from "./sidecar/manager.js";

export const CARD_IDS: readonly CardId[] = [
  "results_quality",
  "price_reaction",
  "shareholding",
  "breakouts",
  "vs_market",
  "valuation",
  "balance_sheet",
  "risks_news",
];

const MAX_QUERY = 64;

/** The part of the SidecarManager the bridge needs. */
export interface Sidecar {
  state(): AppState;
  start(): Promise<void>;
  request(path: string, refresh?: { method: "POST"; upstoxToken: string }): Promise<{ status: number; body: unknown }>;
  post(path: string): Promise<{ status: number; body: unknown }>;
}

export interface Handlers {
  state(): AppState;
  findCompanies(text: unknown): Promise<Answer<Search>>;
  report(companyId: unknown): Promise<Answer<ReportView>>;
  history(companyId: unknown, checkId: unknown): Promise<Answer<HistoryView>>;
  held(companyId: unknown): Promise<Answer<Held>>;
  checks(companyId: unknown): Promise<Answer<ChecksView>>;
  runChecks(companyId: unknown): Promise<Answer<{ progress: CheckProgress }>>;
  restart(): Promise<AppState>;
}

export function makeHandlers(sidecar: Sidecar): Handlers {
  return {
    state: () => sidecar.state(),
    async findCompanies(text) {
      if (typeof text !== "string" || !text.trim()) return refused("type a symbol, a name or an ISIN");
      if (text.length > MAX_QUERY) return refused(`at most ${MAX_QUERY} characters`);
      return ask<Search>(sidecar, `/companies?q=${encodeURIComponent(text.trim())}`);
    },
    async report(companyId) {
      if (!isId(companyId)) return refused("not a company id");
      return ask<ReportView>(sidecar, `/companies/${companyId}/report`);
    },
    async history(companyId, checkId) {
      if (!isId(companyId)) return refused("not a company id");
      if (typeof checkId !== "string" || !(CARD_IDS as readonly string[]).includes(checkId)) {
        return refused("not one of the eight checks");
      }
      return ask<HistoryView>(sidecar, `/companies/${companyId}/history/${checkId}`);
    },
    async held(companyId) {
      if (!isId(companyId)) return refused("not a company id");
      return ask<Held>(sidecar, `/companies/${companyId}/held`);
    },
    async checks(companyId) {
      if (!isId(companyId)) return refused("not a company id");
      return ask<ChecksView>(sidecar, `/companies/${companyId}/checks`);
    },
    async runChecks(companyId) {
      if (!isId(companyId)) return refused("not a company id");
      return ask<{ progress: CheckProgress }>(sidecar, `/companies/${companyId}/checks/run`, "POST");
    },
    async restart() {
      await sidecar.start();
      return sidecar.state();
    },
  };
}

export function isId(v: unknown): v is number {
  return typeof v === "number" && Number.isInteger(v) && v > 0 && v < 1e9;
}

export function refused<T>(reason: string): Answer<T> {
  return { ok: false, error: "bad_request", reason };
}

/** What the sidecar said, as the renderer's answer. */
export function answerOf<T>(status: number, body: unknown): Answer<T> {
  if (status === 200) return { ok: true, data: body as T };
  const err = (body ?? {}) as { error?: string; reason?: string | null };
  return { ok: false, error: err.error ?? `http_${status}`, reason: err.reason ?? null };
}

async function ask<T>(sidecar: Sidecar, path: string, method: "GET" | "POST" = "GET"): Promise<Answer<T>> {
  try {
    const { status, body } = method === "POST" ? await sidecar.post(path) : await sidecar.request(path);
    return answerOf<T>(status, body);
  } catch (err) {
    if (err instanceof SidecarUnavailable) {
      return { ok: false, error: "sidecar_unavailable", reason: err.message };
    }
    return { ok: false, error: "sidecar_request_failed", reason: err instanceof Error ? err.message : String(err) };
  }
}
