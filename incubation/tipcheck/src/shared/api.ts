// What crosses the preload bridge: the channel names, the one call surface the renderer gets, and the
// shapes it reads. The renderer never sees a port or a token and never makes an HTTP request; main
// answers every call by asking the sidecar itself (main/bridge.ts).

export const CHANNELS = {
  state: "tipcheck:state",
  stateChanged: "tipcheck:state-changed",
  findCompanies: "tipcheck:find-companies",
  report: "tipcheck:report",
  history: "tipcheck:history",
  restart: "tipcheck:restart-sidecar",
  logs: "tipcheck:logs",
  upstoxState: "tipcheck:upstox-state",
  upstoxStateChanged: "tipcheck:upstox-state-changed",
  upstoxSaveKeys: "tipcheck:upstox-save-keys",
  upstoxForgetKeys: "tipcheck:upstox-forget-keys",
  upstoxSignIn: "tipcheck:upstox-sign-in",
  upstoxCancel: "tipcheck:upstox-cancel",
  upstoxSignOut: "tipcheck:upstox-sign-out",
} as const;

/** The sidecar's lifecycle, as main's SidecarManager tracks it. */
export type SidecarStatus = "stopped" | "starting" | "running" | "restarting" | "error" | "stopping";

/** Where the store is: /health's `store` block. `null` until the sidecar has answered once. */
export interface StoreHealth {
  state: "preparing" | "ready" | "failed";
  reason: string | null;
  seed_version: string | null;
  built_from_seed: boolean;
  seconds: number | null;
}

export interface AppState {
  sidecar: SidecarStatus;
  restarts: number;
  maxRestarts: number;
  lastError: string | null;
  store: StoreHealth | null;
}

/** A call's answer: the data, or what went wrong in words. Errors never throw across the bridge. */
export type Answer<T> = { ok: true; data: T } | { ok: false; error: string; reason: string | null };

export interface Company {
  company_id: number;
  display_name: string;
  sector: string | null;
  industry: string | null;
  matched?: string;
}

export interface Alias {
  kind: string;
  value: string;
  valid_from: string | null;
  valid_to: string | null;
}

export interface Search {
  query: string;
  companies: Company[];
  more: boolean;
}

/** One stored number: a value or text when `status` is ok, otherwise which kind of not-there. */
export interface Measure {
  name: string;
  value: number | null;
  text: string | null;
  status: string;
  reason: string | null;
}

export interface Result {
  result_id: number;
  subject: string;
  subject_date: string | null;
  version: string;
  code: string | null;
  text: string | null;
  status: string;
  reason: string | null;
  computed_at: string;
}

export interface Answered {
  result: Result;
  measures: Record<string, Measure>;
}

export interface Run {
  run_id: number;
  check_id: string;
  version: string;
  origin: string;
  study_id: string | null;
  status: string;
  reason: string | null;
  data_as_of: string | null;
  started_at: string;
  finished_at: string | null;
  last_checked_at: string | null;
  n_added: number;
  n_overwritten: number;
  n_kept: number;
}

export interface Tally {
  counts: Record<string, number>;
  total: number;
  rule: string;
}

export interface ShareholdingFiling {
  period_end: string;
  broadcast_at: string | null;
  promoter_pct: number | null;
  total_shares: number | null;
  enc_status: string | null;
}

/** The eight cards, as the store's read.report assembles them. */
export interface Report {
  company: Company;
  results_quality: { latest: Answered | null; releases: Answered[]; run: Run | null };
  price_reaction: { releases: Answered[]; tally: Tally; run: Run | null };
  shareholding: {
    latest: ShareholdingFiling | null;
    previous: ShareholdingFiling | null;
    pledged_pct_of_promoter: number | null;
    pledged_pct_of_all: number | null;
    promoter_change_pp: number | null;
    run: Run | null;
  };
  breakouts: { breakouts: Answered[]; count: number; held: number; run: Run | null };
  vs_market: { windows: Record<string, Tally>; run: Run | null };
  valuation: { latest: Answered | null; releases: Answered[]; with_a_pe: number; of: number; run: Run | null };
  balance_sheet: { latest: Answered | null; releases: Answered[]; run: Run | null };
  risks_news: {
    news: { published_at: string; title: string | null; subject: string | null }[];
    corporate_actions: {
      ex_date: string;
      kind: string;
      ratio_num: number | null;
      ratio_den: number | null;
      amount: number | null;
      detail: string | null;
    }[];
    flags: Answered[];
    run: Run | null;
  };
}

export type CardId =
  | "results_quality"
  | "price_reaction"
  | "shareholding"
  | "breakouts"
  | "vs_market"
  | "valuation"
  | "balance_sheet"
  | "risks_news";

export interface ReportView {
  company: Company;
  aliases: Alias[];
  cards: CardId[];
  report: Report;
  latest_runs: Record<string, Run>;
}

export interface HistoryRun {
  run: Run;
  changed: Omit<Result, "result_id">[];
  /** A prior answer kept because one of the three named reasons replaced it. */
  kept: {
    subject: string;
    why: "check_version" | "restatement" | "ca_adjustment";
    cause_ref: string | null;
    version: string;
    code: string | null;
    status: string;
    reason: string | null;
    current_code: string | null;
    current_status: string;
  }[];
}

export interface HistoryView {
  check_id: string;
  runs: HistoryRun[];
}

/**
 * Upstox sign-in, as main tells the renderer about it. Main holds the app's keys and the access token
 * (in the OS keychain) and never sends either here: this is the whole of what the renderer learns.
 */
export interface UpstoxState {
  /** Where the app's own Upstox keys come from: none yet, the keychain, or the environment (a development run). */
  keys: "none" | "keychain" | "environment";
  /** Why nothing can be kept in the keychain on this computer, or null when it can. */
  keychainProblem: string | null;
  /** The redirect URL the sign-in listens on (the saved one, or the default to register). Not a secret. */
  redirectUri: string;
  phase: "signed_out" | "waiting" | "signed_in";
  /** Who is signed in: Upstox's user id and name, from the profile read at sign-in. */
  account: { userId: string; userName: string | null } | null;
  /** When the signed-in session ends (Upstox ends every token at 03:30 IST), ISO 8601 with +05:30. */
  expiresAt: string | null;
  /** When the last session ended by itself, so the screen can ask for a new sign-in. */
  endedAt: string | null;
  /** What went wrong with the last sign-in, in words; never a key, a code or a token. */
  error: string | null;
}

/** What the keys form sends main, once. Main keeps it in the keychain and never sends it back. */
export interface UpstoxKeysInput {
  clientId: string;
  clientSecret: string;
  redirectUri: string;
}

export interface UpstoxBridge {
  state(): Promise<UpstoxState>;
  onState(fn: (state: UpstoxState) => void): void;
  saveKeys(keys: UpstoxKeysInput): Promise<Answer<UpstoxState>>;
  forgetKeys(): Promise<UpstoxState>;
  /** Opens Upstox's sign-in in the system browser and answers at once; the outcome arrives through onState. */
  signIn(): Promise<UpstoxState>;
  cancel(): Promise<UpstoxState>;
  signOut(): Promise<UpstoxState>;
}

/** `window.tipcheck`: everything the renderer can ask for. */
export interface Bridge {
  state(): Promise<AppState>;
  onState(fn: (state: AppState) => void): void;
  findCompanies(text: string): Promise<Answer<Search>>;
  report(companyId: number): Promise<Answer<ReportView>>;
  history(companyId: number, checkId: string): Promise<Answer<HistoryView>>;
  restartSidecar(): Promise<AppState>;
  /** The sidecar log's recent lines (token redacted), for the screen's "what happened". */
  logs(): Promise<string[]>;
  upstox: UpstoxBridge;
}
