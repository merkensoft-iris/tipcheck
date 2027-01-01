// What crosses the preload bridge: the channel names, the one call surface the renderer gets, and the
// shapes it reads. The renderer never sees a port or a token and never makes an HTTP request; main
// answers every call by asking the sidecar itself (main/bridge.ts).

export const CHANNELS = {
  state: "tipcheck:state",
  stateChanged: "tipcheck:state-changed",
  findCompanies: "tipcheck:find-companies",
  report: "tipcheck:report",
  history: "tipcheck:history",
  held: "tipcheck:held",
  pullPrices: "tipcheck:pull-prices",
  checks: "tipcheck:checks",
  runChecks: "tipcheck:run-checks",
  exportCheck: "tipcheck:export-check",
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

/**
 * One stored number: a value or text when `status` is ok, otherwise which kind of not-there. A figure
 * worked out for showing is ok too: its text says how, its reason why the filing does not give it.
 */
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

/** One line of the evidence pack: what findings like this have meant before, and on how many cases. */
export interface EvidenceLine {
  evidence_id: string;
  check_id: string;
  applies_when: string;
  statement: string;
  rate: number | null;
  n: number | null;
  base_rate: number | null;
  universe: string | null;
  study_id: string;
  source_ref: string;
  pack_version: string;
}

/** A card's "what this has meant before": the pack's line for its finding, or why none applies. */
export interface MeantBefore {
  line: EvidenceLine | null;
  /** The line it is read against: no signs, for a quarter with signs underneath. */
  against: EvidenceLine | null;
  none_because: string | null;
  /** The evidence pack the store holds, and the date it was measured. */
  pack: { version: string | null; dated: string | null };
}

/** What a stock is read against: the Nifty, its sector's index, the average stock and the median stock. */
export type MarketId = "nb" | "sec" | "avg" | "med";

/** Card 2. The tally counts every release with a move, `not judged` among them. */
export interface ReactionCard {
  releases: Answered[];
  tally: Tally;
  /** The latest release with a move, judged or not: the one whose figures the card shows. */
  latest: Answered | null;
  /** How many releases the app answered, and how many still have the studies' answer. */
  app: number;
  studies: number;
  run: Run | null;
  meant_before: MeantBefore;
}

/** Card 5. Windows are keyed by their length in sessions: 21 is about a month, 63 about a quarter. */
export interface MarketCard {
  /** How often it beat the Nifty. */
  windows: Record<string, Tally>;
  /** How often it beat each of the four. */
  against: Record<string, Record<MarketId, Tally>>;
  latest: Answered | null;
  /** The latest release followed for a full month: the one whose figures the card shows. */
  followed: Answered | null;
  /** How many releases the app answered, and how many still have the studies' answer. */
  app: number;
  studies: number;
  /** The releases with no window to count, and which kind of gap each is. */
  gaps: { subject: string; subject_date: string | null; status: string; reason: string | null }[];
  run: Run | null;
  meant_before: MeantBefore;
}

/** What card 4 draws: closes, the base on them and the days to mark. */
export interface BreakoutChart {
  closes: { day: string; close: number }[];
  base: { start: string; end: string; top: number; bottom: number } | null;
  breakout: string | null;
  fell_back: string | null;
}

/** Card 4. Until the app has run the check, `state` is null and the counts are over the studies' answers. */
export interface BreakoutsCard {
  breakouts: Answered[];
  count: number;
  held: number;
  /** Those whose 20 sessions are in, which alone can have held or not. */
  finished: number;
  open: number;
  /** The studies' answers the app's run did not write over. */
  earlier: { count: number; held: number };
  /** Where the stock stood at its last stored close, or why that is not read. */
  state: Answered | null;
  chart: BreakoutChart | null;
  run: Run | null;
  meant_before: MeantBefore;
  /** The studies' answer on buying breakouts; null when they do not cover this stock. */
  no_edge: EvidenceLine | null;
}

/** The eight cards, as the store's read.report assembles them. Each carries its meant-before line. */
export interface Report {
  company: Company;
  results_quality: { latest: Answered | null; releases: Answered[]; run: Run | null; meant_before: MeantBefore };
  price_reaction: ReactionCard;
  shareholding: {
    latest: ShareholdingFiling | null;
    previous: ShareholdingFiling | null;
    pledged_pct_of_promoter: number | null;
    pledged_pct_of_all: number | null;
    promoter_change_pp: number | null;
    filings: unknown[];
    run: Run | null;
    meant_before: MeantBefore;
  };
  breakouts: BreakoutsCard;
  vs_market: MarketCard;
  /** Card 6. `app` and `studies`: how many releases the app valued, and how many still have the studies' answer. */
  valuation: { latest: Answered | null; releases: Answered[]; with_a_pe: number; of: number; app: number; studies: number; run: Run | null; meant_before: MeantBefore };
  balance_sheet: { latest: Answered | null; releases: Answered[]; run: Run | null; meant_before: MeantBefore };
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
    /** The check's answer for the company now: pledges and NSE's surveillance file. */
    risks: Answered | null;
    /** The company's newest results release in the store, whether or not its news window is answered. */
    newest_release: { subject: string; period_end: string } | null;
    run: Run | null;
    meant_before: MeantBefore;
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

/** How much of one kind of data the store holds, from when to when, and when it was last fetched. */
export interface HeldSpan {
  count: number;
  first: string | null;
  last: string | null;
  fetched_at: string | null;
}

/** The same for a kind kept per company; `companies` is how many companies the store has any of it for. */
export interface HeldKind extends HeldSpan {
  companies: number;
}

export interface HeldFilings extends HeldKind {
  /** Filings that were listed with no file to read. */
  no_file: number;
  /** The latest filing's own form: "banking" for a bank. */
  format: string | null;
}

/** What the store really holds for one company: the sidecar's read.held. */
export interface Held {
  /** Companies in the store. */
  companies: number;
  results: HeldFilings;
  shareholding: HeldFilings;
  corporate_actions: HeldKind;
  news: HeldKind;
  prices: HeldSpan & {
    /** What Upstox is asked for; null when the store has no current ISIN for the company. */
    instrument_key: string | null;
    /** The last request to Upstox that left a record, a failed one included. */
    last_try: { fetched_at: string; outcome: "content" | "unchanged" | "absent" | "failed" | "refused"; detail: string | null } | null;
    /** Prices held for this company that are not that series: an earlier ISIN's, or NSE's unadjusted ones. */
    others: (HeldSpan & { instrument_key: string; vendor: string })[];
  };
  benchmarks: Record<string, HeldSpan>;
  /** What a pull brings after the company's own prices, in order, by its key in `benchmarks`. */
  pulls: PulledWith[];
  /** Why there is no sector index among them; null when there is one. */
  no_sector_index: string | null;
}

export interface PulledWith {
  route: string;
  name: string;
}

/** One check's line on "Run the checks", as the sidecar's runner reports it. */
export interface CheckStep {
  check_id: string;
  title: string;
  card_order: number;
  version: string;
  state: "waiting" | "running" | "done" | "partial" | "cant_run" | "failed";
  /** What it is doing now, in words, while it runs. */
  doing: string | null;
  /** How it ended, in words. */
  said: string | null;
  reason: string | null;
  /** The run it wrote; null when a run that found nothing new wrote none. */
  run_id: number | null;
  added: number;
  overwritten: number;
  kept: number;
  started_at: string | null;
  finished_at: string | null;
}

/** How far a run of the checks for one company has got. */
export interface CheckProgress {
  company_id: number;
  started_at: string;
  finished_at: string | null;
  running: boolean;
  steps: CheckStep[];
}

/** "Run the checks" for one company: the checks the app runs, the latest run of it, and every card's latest run. */
export interface ChecksView {
  cards: CardId[];
  registered: { check_id: string; title: string; card_order: number; version: string }[];
  progress: CheckProgress | null;
  latest_runs: Record<string, Run>;
}

/** What the user was told, as the pick screen takes it. Optional, and kept in this window only. */
export interface Tip {
  claims: string[];
  saidBy: string | null;
  words: string;
}

/** What a price refresh did (sidecar/README.md, "Refreshing prices"). */
export interface PriceRefresh {
  what: "first_pull" | "topped_up" | "repulled" | "nothing_new";
  /** Why the history was pulled again, in words; null otherwise. */
  reason: string | null;
  first_date: string;
  last_date: string;
  bars: number;
  bars_added: number;
  added_from: string | null;
  added_to: string | null;
  /** The last day whose session was over when the refresh started. */
  checked_through: string;
  volume_differences: number;
  requests: number;
}

/** How one of the prices pulled after the company's own ended. */
export type BenchmarkPull = PulledWith &
  ({ state: "came"; result: PriceRefresh } | { state: "failed"; error: string; reason: string | null } | { state: "not_asked" });

/** What one press of "Pull prices" did: the company's own prices, then what came after them. */
export interface Pulled extends PriceRefresh {
  benchmarks: BenchmarkPull[];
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
  /** What the store holds for the company. Reads only. */
  held(companyId: number): Promise<Answer<Held>>;
  /** Bring up to date from Upstox the company's day prices, then the Nifty fund's and its sector index's: minutes at worst. */
  pullPrices(companyId: number): Promise<Answer<Pulled>>;
  /** The checks the app runs for the company, and how far its latest run got. Reads only. */
  checks(companyId: number): Promise<Answer<ChecksView>>;
  /** Start the checks for the company; answered at once, then followed with `checks`. */
  runChecks(companyId: number): Promise<Answer<{ progress: CheckProgress }>>;
  /** Write the finished file where the system's save dialog says; `saved` is false when it was cancelled. */
  exportCheck(company: string, html: string): Promise<Answer<{ saved: boolean }>>;
  restartSidecar(): Promise<AppState>;
  /** The sidecar log's recent lines (tokens redacted), for the screen's "what happened". */
  logs(): Promise<string[]>;
  upstox: UpstoxBridge;
}
