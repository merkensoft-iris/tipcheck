// One made-up company with all eight cards, for the export's tests and `npm run look`. Every name,
// price and figure here is invented; the prices are round numbers on a straight line, not a market's.

const num = (value) => ({ value, text: null, status: "ok", reason: null });
const str = (text) => ({ value: null, text, status: "ok", reason: null });
const gap = (status, reason) => ({ value: null, text: null, status, reason });

let id = 0;
const answer = (subject, subject_date, code, measures, over = {}) => ({
  result: { result_id: ++id, subject, subject_date, version: "1.0.0", code, text: null, status: "ok", reason: null, computed_at: "2027-01-01T09:30:00+05:30", ...over },
  measures,
});
const run = (check_id, over = {}) => ({
  run_id: ++id, check_id, version: "1.0.0", origin: "app", study_id: null, status: "done", reason: null, data_as_of: "2026-12-29",
  started_at: "2027-01-01T09:29:00+05:30", finished_at: "2027-01-01T09:30:00+05:30", last_checked_at: null, n_added: 3, n_overwritten: 0, n_kept: 0, ...over,
});
const study = { version: "v4", computed_at: "2026-12-14T00:00:00+05:30" };
const studyRun = (check_id, over = {}) => run(check_id, { origin: "study_import", study_id: "a-made-up-study", version: "v4", finished_at: "2026-12-14T00:00:00+05:30", data_as_of: "2026-09-30", ...over });
const meant = (statement, n) => ({
  line: { evidence_id: "made-up", check_id: "", applies_when: "", statement, rate: null, n, base_rate: null, universe: "made-up stocks, 2018-2026", study_id: "made-up", source_ref: "a-made-up-study/answer.md:1", pack_version: "made-up" },
  against: null, none_because: null, pack: { version: "made-up", dated: "2026-12-14" },
});

const DAYS = [];
for (let day = new Date(Date.UTC(2026, 9, 1)); DAYS.length < 62; day = new Date(day.getTime() + 86_400_000)) {
  if (day.getUTCDay() % 6) DAYS.push(day.toISOString().slice(0, 10));
}
const CLOSES = DAYS.map((day, i) => ({ day, close: i < 12 ? 80 + i : i < 55 ? 96 + (i % 4) : 100 + 2 * (i - 54) }));

/** `over` is laid on the report's cards, whole cards at a time. */
export function madeUpView({ name = "MADEUP", report = {} } = {}) {
  const company = { company_id: 1, display_name: name, sector: "Made-up sector", industry: "Made-up industry" };
  const base = { range_start: str(DAYS[12]), range_end: str(DAYS[54]), range_sessions: num(43), range_top: num(99.5), range_bottom: num(95.5), depth: num(4.19) };
  const broke = answer(`breakout/${DAYS[55]}`, DAYS[55], "open", { ...base, breakout_close: num(102), sessions_after: num(6), volume_ratio_50d: num(1.5), rise_confirmed_5pct: str("yes"), from_breakout_21_ret: gap("too_recent", "needs 21 sessions after it, and 6 are in"), from_breakout_21_x_nb: gap("too_recent", "needs 21 sessions after it, and 6 are in"), from_breakout_21_x_sec: gap("too_recent", "needs 21 sessions after it, and 6 are in") });
  const reaction = (when, code) => answer(`release/${when}/C`, when, code, { reaction_return: num(3), reaction_session: str("2026-11-03"), market_move: num(1), excess_vs_market: num(2), average_move: gap("unavailable", "NSE's whole-market files are not loaded on this computer"), median_move: gap("unavailable", "NSE's whole-market files are not loaded on this computer") });
  const reactions = [reaction("2026-03-31", "followed"), reaction("2026-06-30", "ignored"), reaction("2026-09-30", "followed")];
  const followed = answer("release/2026-06-30/C", "2026-06-30", null, { fwd_bought: str("2026-08-04"), fwd21_ret: num(5), fwd63_ret: num(9), fwd21_nb: num(2), fwd21_x_nb: num(3), fwd63_nb: num(4), fwd63_x_nb: num(5) });
  const tally = (beat, total) => ({ counts: { beat }, total, rule: "complete windows only" });
  const rq = answer("release/2026-09-30/C", "2026-09-30", "up", { profit: num(200e7), profit_base: num(160e7), profit_change: num(25), revenue: num(1500e7), eps: num(10), revenue_yoy: num(12), margin: num(18), margin_change: num(-1), signs_against: num(1), signs_list: str("operating margin lower") });
  const cards = {
    results_quality: { latest: rq, releases: [rq], run: run("results_quality"), meant_before: meant("With one sign against the headline, a made-up share of prices followed.", 700) },
    price_reaction: { releases: reactions, tally: { counts: { followed: 2, ignored: 1 }, total: 3, rule: "every priced release" }, latest: reactions[2], app: 3, studies: 0, run: run("price_reaction"), meant_before: meant("A made-up share of prices went with the results.", 3000) },
    shareholding: { latest: { period_end: "2026-09-30", broadcast_at: "2026-10-12T00:00:00+05:30", promoter_pct: 50, total_shares: 1e7, enc_status: null }, previous: null, pledged_pct_of_promoter: 0, pledged_pct_of_all: 0, promoter_change_pp: null, filings: [{}], run: studyRun("shareholding"), meant_before: meant("What promoters hold said nothing about the next month.", 500) },
    breakouts: { breakouts: [broke], count: 1, held: 0, finished: 0, open: 1, earlier: { count: 0, held: 0 }, state: answer("company", DAYS.at(-1), "holding", base), chart: { closes: CLOSES, base: { start: DAYS[12], end: DAYS[54], top: 99.5, bottom: 95.5 }, breakout: DAYS[55], fell_back: null }, run: run("breakouts"), meant_before: meant("A made-up share of breakouts held.", 10000), no_edge: meant("Buying one made no difference.", 10000).line },
    vs_market: { windows: { 21: tally(2, 3), 63: tally(1, 2) }, against: { 21: { nb: tally(2, 3) }, 63: { nb: tally(1, 2) } }, latest: followed, followed, app: 3, studies: 0, gaps: [], run: run("vs_market", { status: "partial", reason: "NSE's whole-market files are not loaded on this computer" }), meant_before: meant("After such a result, a made-up share beat the Nifty fund.", 500) },
    valuation: { latest: answer("release/2026-09-30/C", "2026-09-30", null, { price: num(112), price_date: str("2026-10-30"), pe: num(20), pe_vs_own_median: num(1.1), pb: num(3), ev_ebitda: gap("held_back", "the made-up check on it failed"), market_value: num(3000e7) }, study), releases: [], with_a_pe: 1, of: 1, run: studyRun("valuation"), meant_before: meant("The P/E said nothing about the next month.", 900) },
    balance_sheet: { latest: null, releases: [], run: null, meant_before: { line: null, against: null, none_because: "there is no quarter to read", pack: { version: "made-up", dated: "2026-12-14" } } },
    risks_news: { news: [], corporate_actions: [], flags: [], risks: null, newest_release: null, run: null, meant_before: meant("Bad news before a result was rare.", 400) },
    ...report,
  };
  return {
    company,
    aliases: [],
    cards: ["results_quality", "price_reaction", "shareholding", "breakouts", "vs_market", "valuation", "balance_sheet", "risks_news"],
    report: { company, ...cards },
    latest_runs: Object.fromEntries(Object.entries(cards).filter(([, c]) => c.run).map(([k, c]) => [k, c.run])),
  };
}

const none = { count: 0, first: null, last: null, fetched_at: null };
const kind = (count, first, last) => ({ count, first, last, fetched_at: "2026-12-14T00:00:00+05:30", companies: 3, no_file: 0, format: null });
export const madeUpHeld = {
  companies: 10,
  results: kind(12, "2024-03-31", "2026-09-30"),
  shareholding: kind(8, "2025-03-31", "2026-09-30"),
  corporate_actions: { ...none, companies: 3 },
  news: { ...none, companies: 3 },
  prices: { count: DAYS.length, first: DAYS[0], last: DAYS.at(-1), fetched_at: "2026-12-29T20:30:00+05:30", instrument_key: "NSE_EQ|MADEUP000001", last_try: null, others: [] },
  benchmarks: { niftybees: none },
  pulls: [{ route: "niftybees", name: "NIFTYBEES (the Nifty 50 fund)" }],
  no_sector_index: "the store has no index for a made-up sector",
};

const SIGNED_OUT = { keys: "none", keychainProblem: null, redirectUri: "http://127.0.0.1:47615/upstox/callback", phase: "signed_out", account: null, expiresAt: null, endedAt: null, error: null };

/** The preload's surface over that one company; `over` replaces any call. */
export function madeUpBridge(view = madeUpView(), over = {}) {
  const ok = async (data) => ({ ok: true, data });
  const state = { sidecar: "running", restarts: 0, maxRestarts: 5, lastError: null, store: { state: "ready", reason: null, seed_version: "made-up", built_from_seed: false, seconds: null } };
  return {
    state: async () => state,
    onState: () => {},
    findCompanies: () => ok({ query: "", companies: [view.company], more: false }),
    report: () => ok(view),
    held: () => ok(madeUpHeld),
    history: () => ok({ check_id: "", runs: [] }),
    checks: () => ok({ cards: view.cards, registered: ["results_quality", "price_reaction", "breakouts", "vs_market"].map((check_id) => ({ check_id, title: check_id, card_order: 1, version: "1.0.0" })), progress: null, latest_runs: view.latest_runs }),
    logs: async () => [],
    restartSidecar: async () => state,
    upstox: { state: async () => SIGNED_OUT, onState: () => {} },
    exportCheck: () => ok({ saved: false }),
    ...over,
  };
}
