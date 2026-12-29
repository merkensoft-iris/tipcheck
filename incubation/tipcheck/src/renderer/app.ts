// The screen: pick a company from the store, see what is held for it and pull its prices (pull.ts),
// and read its latest stored report - the eight cards in the Phase 1 order, each with its latest run in the header and a History control
// inside it listing the earlier runs, newest first. Everything comes over the bridge (window.tipcheck);
// this page makes no request of its own. Every node is built with textContent, never innerHTML.
//
// `mountApp` takes the document and the bridge, so the tests mount it in jsdom against a bridge that
// reaches a real sidecar over the seeded store.

import type { Answered, AppState, Bridge, CardId, Company, Held, HistoryRun, Report, ReportView, Run } from "../shared/api.js";
import {
  KEPT_WHY,
  ORIGIN_WORDS,
  RUN_STATUS_WORDS,
  date,
  maybe,
  measure,
  quarter,
  statusWords,
  subject,
  type Kind,
  type Shown,
} from "./format.js";
import { BANK_FIGURE, cardGaps, coverage, isBank, noResults, noShareholding, notReported } from "./gaps.js";
import { mountPull } from "./pull.js";

export const CARD_TITLES: Record<CardId, string> = {
  results_quality: "Results quality",
  price_reaction: "How price took past results",
  shareholding: "Shareholding and pledges",
  breakouts: "Breakouts and base",
  vs_market: "Against the market",
  valuation: "Valuation",
  balance_sheet: "Balance sheet and cash",
  risks_news: "Risks and news",
};

/** Where each card's claim comes from: the Phase 1 badge. */
const CARD_BADGE: Record<CardId, string> = {
  results_quality: "the filings",
  price_reaction: "this stock's own history",
  shareholding: "the filings",
  breakouts: "this stock's own history",
  vs_market: "the market",
  valuation: "the filings and the price",
  balance_sheet: "the filings",
  risks_news: "the filings and the news",
};

const SEARCH_DELAY_MS = 150;

type Fact = [label: string, shown: Shown];

export interface App {
  /** Resolves once no search, report or history call is pending and no search is waiting to run. */
  idle(): Promise<void>;
}

export function mountApp(doc: Document, bridge: Bridge): App {
  const el = <K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string): HTMLElementTagNameMap[K] => {
    const node = doc.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const $ = (id: string) => doc.getElementById(id) as HTMLElement;

  const status = $("status");
  const input = $("search") as HTMLInputElement;
  const results = $("results");
  const reportBox = $("report");

  let pending = 0;
  let waiters: (() => void)[] = [];
  const track = async <T>(work: Promise<T>): Promise<T> => {
    pending++;
    try {
      return await work;
    } finally {
      pending--;
      if (pending === 0) {
        const done = waiters;
        waiters = [];
        done.forEach((fn) => fn());
      }
    }
  };
  const idle = () => (pending === 0 ? Promise.resolve() : new Promise<void>((resolve) => waiters.push(resolve)));

  const pull = mountPull(doc, bridge, {
    el,
    track,
    reload: (companyId) => {
      if (companyId === chosen) void openReport(companyId, true);
    },
  });

  // --- the status line: the sidecar and the store ------------------------------------------

  let state: AppState | null = null;
  const storeReady = () => state?.sidecar === "running" && state.store?.state === "ready";

  function renderState(next: AppState): void {
    const wasReady = storeReady();
    state = next;
    status.replaceChildren();
    status.className = "status";
    const line = (text: string, cls = "") => status.append(el("span", cls, text));
    const store = next.store;
    switch (next.sidecar) {
      case "starting":
        line("Starting TipCheck's engine…");
        break;
      case "restarting":
        status.classList.add("warn");
        line(`The engine stopped (${next.lastError ?? "no reason given"}). Restarting, try ${next.restarts} of ${next.maxRestarts}…`);
        break;
      case "error": {
        status.classList.add("bad");
        line(`TipCheck's engine could not be started: ${next.lastError ?? "no reason given"}.`);
        const retry = el("button", "", "Try again");
        retry.addEventListener("click", () => void track(bridge.restartSidecar()).then(renderState));
        status.append(retry);
        const log = el("details", "log");
        log.append(el("summary", "", "What happened"));
        const pre = el("pre");
        log.append(pre);
        log.addEventListener("toggle", () => {
          if (log.open) void track(bridge.logs()).then((lines) => (pre.textContent = lines.slice(-60).join("\n")));
        });
        status.append(log);
        break;
      }
      case "running":
        if (!store || store.state === "preparing") {
          line("Preparing your store from the seed — on the first start and after an update, it can take a minute or so…");
        } else if (store.state === "failed") {
          status.classList.add("bad");
          line(`The store could not be prepared: ${store.reason ?? "no reason given"}.`);
        } else {
          status.classList.add("ok");
          line(`Store ready · seed ${store.seed_version ?? "unknown"}${store.built_from_seed && store.seconds !== null ? ` · built in ${Math.round(store.seconds)} s` : ""}`);
        }
        break;
      default:
        line(next.sidecar === "stopping" ? "Stopping…" : "Stopped.");
    }
    input.disabled = !storeReady();
    input.placeholder = storeReady() ? "Company symbol, name or ISIN — e.g. NAZARA, PVR" : "Waiting for the store…";
    pull.setApp(next);
    if (!wasReady && storeReady()) {
      if (input.value.trim()) scheduleSearch();
      if (chosen !== null) void openReport(chosen, true);
    }
  }

  // --- pick a company ----------------------------------------------------------------------

  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let releaseTimer: (() => void) | null = null;
  let searchSeq = 0;

  function scheduleSearch(): void {
    if (searchTimer) clearTimeout(searchTimer);
    if (!releaseTimer) {
      // A waiting search counts as pending work, so `idle()` covers the debounce too.
      void track(new Promise<void>((resolve) => (releaseTimer = resolve)));
    }
    searchTimer = setTimeout(() => {
      searchTimer = null;
      const release = releaseTimer;
      releaseTimer = null;
      void runSearch(input.value).finally(() => release?.());
    }, SEARCH_DELAY_MS);
  }

  async function runSearch(text: string): Promise<void> {
    const seq = ++searchSeq;
    if (!text.trim()) {
      results.replaceChildren();
      return;
    }
    const answer = await track(bridge.findCompanies(text));
    if (seq !== searchSeq) return;
    results.replaceChildren();
    if (!answer.ok) {
      results.append(el("p", "na", `Could not search: ${statusWords(answer.error, answer.reason)}`));
      return;
    }
    if (answer.data.companies.length === 0) {
      results.append(el("p", "na", `No company in the store starts with “${text.trim()}”.`));
      return;
    }
    for (const company of answer.data.companies) results.append(companyButton(company));
    if (answer.data.more) results.append(el("p", "muted", "More match; type more of the name to narrow it."));
  }

  function companyButton(company: Company): HTMLElement {
    const button = el("button", "pick");
    button.dataset.companyId = String(company.company_id);
    button.append(el("span", "sym", company.display_name));
    const where = [company.sector, company.industry].filter(Boolean).join(" · ");
    if (where) button.append(el("span", "muted", where));
    if (company.matched && !company.matched.endsWith(`:${company.display_name}`)) {
      button.append(el("span", "tag", `found by ${company.matched.replace(":", " ")}`));
    }
    button.addEventListener("click", () => void openReport(company.company_id));
    return button;
  }

  input.addEventListener("input", scheduleSearch);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") (results.querySelector("button.pick") as HTMLButtonElement | null)?.click();
  });

  // --- the report ----------------------------------------------------------------------------

  let reportSeq = 0;
  let chosen: number | null = null;

  /** Read the company's report and what is held for it. `again` keeps what is on screen until, and
   * unless, there is something to replace it with. */
  async function openReport(companyId: number, again = false): Promise<void> {
    const seq = ++reportSeq;
    chosen = companyId;
    results.querySelectorAll("button.pick").forEach((b) => b.classList.toggle("on", b.getAttribute("data-company-id") === String(companyId)));
    if (!again) {
      pull.show(null);
      reportBox.replaceChildren(el("p", "muted", "Reading the stored report…"));
    }
    const [answer, held] = await track(Promise.all([bridge.report(companyId), bridge.held(companyId)]));
    if (seq !== reportSeq || (again && !(answer.ok && held.ok))) return;
    if (!answer.ok) {
      reportBox.replaceChildren(el("p", "na", `Could not read the report: ${statusWords(answer.error, answer.reason)}`));
      return;
    }
    const cards = () => [...reportBox.querySelectorAll<HTMLElement>("section.card")];
    const history = (card: HTMLElement) => card.querySelector<HTMLDetailsElement>("details.history");
    const open = new Set(again ? cards().filter((c) => history(c)?.open).map((c) => c.dataset.card) : []);
    reportBox.replaceChildren(...renderReport(answer.data, held.ok ? held.data : null));
    pull.show({ view: answer.data, held });
    for (const card of cards()) {
      const kept = history(card);
      if (kept && open.has(card.dataset.card)) kept.open = true;
    }
  }

  function renderReport(view: ReportView, held: Held | null): HTMLElement[] {
    const head = el("header", "company");
    head.dataset.companyId = String(view.company.company_id);
    head.append(el("h2", "", view.company.display_name));
    const where = [view.company.sector, view.company.industry].filter(Boolean).join(" · ");
    if (where) head.append(el("span", "muted", where));
    const others = view.aliases.filter((a) => a.value !== view.company.display_name);
    if (others.length) {
      head.append(
        el("p", "muted", `Also known as ${others.map((a) => `${a.value} (${a.kind.replace("_", " ")}${a.valid_to ? `, until ${date(a.valid_to)}` : ""})`).join(", ")}`),
      );
    }
    const runs = Object.values(view.latest_runs);
    const origins = new Set(runs.map((r) => r.origin));
    const note =
      runs.length === 0
        ? "TipCheck holds no stored answer for this company yet."
        : origins.size === 1 && origins.has("study_import")
          ? "These are the stored answers: the studies' results, imported once into this store. No check has been run on this computer yet; the report has no overall score."
          : "These are the stored answers, each card with its latest run. The report has no overall score.";
    head.append(el("p", "note", note));
    if (held && held.prices.count > 0) {
      head.append(el("p", "note", `Prices are held to ${date(held.prices.last)}. No answer below was computed from them.`));
    }

    const grid = el("div", "cards");
    view.cards.forEach((card, i) => grid.append(renderCard(view, held, card, i + 1)));
    return [head, grid];
  }

  function renderCard(view: ReportView, held: Held | null, card: CardId, n: number): HTMLElement {
    const run = (view.report[card] as { run: Run | null }).run;
    const facts = cardFacts(view.report, card, held);
    const box = el("section", "card");
    box.dataset.card = card;
    const top = el("div", "card-top");
    top.append(el("h3", "", `${n} · ${CARD_TITLES[card]}`), el("span", "badge", CARD_BADGE[card]));
    box.append(top);
    box.append(el("p", "run", run ? runLine(run) : "Not run for this company: no stored answer."));
    if ((!run && facts.every(([, shown]) => shown.missing)) || (card === "balance_sheet" && isBank(held))) box.classList.add("absent");
    const dl = el("dl", "facts");
    for (const [label, shown] of facts) {
      const row = el("div");
      row.append(el("dt", "", label), el("dd", shown.missing ? "na" : "v", shown.text));
      dl.append(row);
    }
    box.append(dl);
    for (const gap of cardGaps(view, held, card)) box.append(el("p", "gap na", gap));
    const rule = cardRule(view.report, card);
    if (rule) box.append(el("p", "rule", rule));
    if (run) box.append(historyControl(view.company.company_id, card));
    return box;
  }

  // --- History: every run of the check for this company, newest first -------------------------

  function historyControl(companyId: number, card: CardId): HTMLElement {
    const details = el("details", "history");
    details.append(el("summary", "", "History"));
    const body = el("div", "runs");
    details.append(body);
    let loaded = false;
    details.addEventListener("toggle", () => {
      if (!details.open || loaded) return;
      loaded = true;
      body.replaceChildren(el("p", "muted", "Reading the run log…"));
      void track(bridge.history(companyId, card)).then((answer) => {
        if (!answer.ok) {
          loaded = false;
          body.replaceChildren(el("p", "na", `Could not read the history: ${statusWords(answer.error, answer.reason)}`));
          return;
        }
        body.replaceChildren(...(answer.data.runs.length ? answer.data.runs.map(historyRun) : [el("p", "muted", "No runs.")]));
      });
    });
    return details;
  }

  function historyRun(entry: HistoryRun): HTMLElement {
    const box = el("div", "hrun");
    box.dataset.runId = String(entry.run.run_id);
    box.append(el("p", "", runLine(entry.run)));
    if (entry.changed.length) {
      const changed = el("details");
      changed.append(el("summary", "", `${entry.changed.length} answer${entry.changed.length === 1 ? "" : "s"} written by this run`));
      const list = el("ul");
      for (const c of entry.changed) {
        const said = c.status === "ok" ? c.code ?? c.text ?? "answered" : statusWords(c.status, c.reason);
        list.append(el("li", c.status === "ok" ? "" : "na", `${subject(c.subject)}: ${said}`));
      }
      changed.append(list);
      box.append(changed);
    }
    for (const k of entry.kept) {
      const before = k.status === "ok" ? k.code ?? "answered" : statusWords(k.status, k.reason);
      const now = k.current_status === "ok" ? k.current_code ?? "answered" : statusWords(k.current_status, null);
      box.append(el("p", "kept", `${subject(k.subject)}: was ${before} (${k.version}), now ${now} — kept because of ${KEPT_WHY[k.why] ?? k.why}${k.cause_ref ? ` (${k.cause_ref})` : ""}`));
    }
    return box;
  }

  bridge.onState(renderState);
  void track(bridge.state()).then((s) => s && renderState(s));
  return { idle };
}

// --- the words on a card -------------------------------------------------------------------------

export function runLine(run: Run): string {
  const parts = [
    `${RUN_STATUS_WORDS[run.status] ?? run.status} ${date(run.finished_at ?? run.started_at)}`,
    run.origin === "study_import" && run.study_id ? `imported from the study ${run.study_id}` : `${ORIGIN_WORDS[run.origin] ?? run.origin}, ${run.version}`,
  ];
  if (run.data_as_of) parts.push(`data to ${date(run.data_as_of)}`);
  parts.push(`added ${run.n_added}, overwrote ${run.n_overwritten}, kept ${run.n_kept}`);
  if (run.reason) parts.push(run.reason);
  if (run.last_checked_at && run.finished_at && run.last_checked_at.slice(0, 10) > run.finished_at.slice(0, 10)) {
    parts.push(`checked ${date(run.last_checked_at)}, nothing new`);
  }
  return parts.join(" · ");
}

const m = (a: Answered | null | undefined, name: string, kind: Kind = "text"): Shown => measure(a?.measures[name], kind);
const text = (s: string, missing = false): Shown => ({ text: s, missing });
const joined = (...parts: Shown[]): Shown => ({ text: parts.map((p) => p.text).join(" "), missing: parts.some((p) => p.missing) });

/** Money with how it was worked out, when it was: "₹39.2 cr (half-year less June; worked out, not reported)". */
const figure = (a: Answered, name: string): Shown => {
  const how = a.measures[name]?.status === "ok" ? a.measures[name]?.text : null;
  return how ? joined(m(a, name, "crore"), text(`(${how})`)) : m(a, name, "crore");
};

export function cardFacts(r: Report, card: CardId, held: Held | null = null): Fact[] {
  // A figure not recorded for a bank is one that is not worked out for banks, not one gone missing.
  const unlessBank = (a: Answered, name: string, kind: Kind): Shown =>
    isBank(held) && !a.measures[name] ? text(BANK_FIGURE, true) : m(a, name, kind);
  switch (card) {
    case "results_quality": {
      const a = r.results_quality.latest;
      if (!a) return [["Latest quarter", text(noResults(held), true)]];
      const signs = a.measures.signs_against;
      // A quarter its filing does not give alone was judged by no check: nothing is set against it.
      const why = notReported(a);
      const underneath: Shown = why
        ? text("no headline to read against: the quarter is not judged", true)
        : signs && signs.status === "ok" && signs.value !== null
          ? signs.value > 0
            ? text(`${a.result.code === "down" ? "better" : "weaker"} underneath: ${a.measures.signs_list?.text ?? "signs recorded"}`)
            : text("no signs against the headline")
          : m(a, "signs_against");
      return [
        ["Latest quarter", text(`${subject(a.result.subject)} · profit ${why ? "not judged" : a.result.code ?? statusWords(a.result.status, a.result.reason)}`)],
        ["Profit", why ? figure(a, "profit") : joined(figure(a, "profit"), text("against"), m(a, "profit_base", "crore"))],
        ...(a.measures.revenue ? [["Revenue", figure(a, "revenue")] as Fact] : []),
        ...(a.measures.eps ? [["EPS", m(a, "eps", "rupees")] as Fact] : []),
        ["Revenue, year on year", why ? text(`not compared: ${why}`, true) : m(a, "revenue_yoy", "pct")],
        ["Operating margin", joined(m(a, "margin", "pct_unsigned"), text("·"), m(a, "margin_change", "pts"))],
        ["Underneath", underneath],
        ["Releases stored", text(String(r.results_quality.releases.length))],
      ];
    }
    case "price_reaction": {
      const t = r.price_reaction.tally;
      if (!t.total) {
        const gaps = new Map<string, number>();
        for (const a of r.price_reaction.releases) {
          const words = statusWords(a.result.status, null);
          gaps.set(words, (gaps.get(words) ?? 0) + 1);
        }
        const why = [...gaps].map(([words, n]) => `${n} ${words}`).join(", ");
        return [["Releases judged", text(why ? `none: ${why}` : noResults(held), true)]];
      }
      const c = (k: string) => t.counts[k] ?? 0;
      const latest = [...r.price_reaction.releases].reverse().find((a) => a.result.status === "ok");
      const facts: Fact[] = [
        ["Moved with the results", text(`${c("followed")} of ${t.total}`)],
        ["Barely moved", text(`${c("ignored")} of ${t.total}`)],
        ["Moved against them", text(`${c("opposed")} of ${t.total}`)],
      ];
      if (c("not judged")) facts.push(["Not judged", text(`${c("not judged")} of ${t.total}`)]);
      facts.push([
        "Latest judged release",
        latest ? joined(text(`${subject(latest.result.subject)}: ${latest.result.code ?? "not judged"},`), m(latest, "reaction_return", "pct"), text("next day")) : text("none judged", true),
      ]);
      return facts;
    }
    case "shareholding": {
      const s = r.shareholding;
      if (!s.latest) return [["Latest quarter-end filing", text(noShareholding(held), true)]];
      return [
        ["Promoters hold", joined(maybe(s.latest.promoter_pct, "pct2"), text(`at ${date(s.latest.period_end)}`))],
        ["Pledged, of promoters' shares", maybe(s.pledged_pct_of_promoter, "pct_unsigned")],
        ["Pledged, of all shares", maybe(s.pledged_pct_of_all, "pct_unsigned")],
        ["Change since the quarter before", s.previous ? maybe(s.promoter_change_pp, "pts") : text("no earlier filing stored", true)],
        ["Filed", s.latest.broadcast_at ? text(date(s.latest.broadcast_at)) : text("not recorded", true)],
      ];
    }
    case "breakouts": {
      const b = r.breakouts;
      const latest = b.breakouts.at(-1);
      return [
        ["Breakouts out of a base", text(b.count ? `${b.count}, ${b.held} held` : "none stored", !b.count)],
        ["Latest", latest ? text(`${date(latest.result.subject_date ?? latest.result.subject.split("/")[1])}: ${latest.result.code ?? statusWords(latest.result.status, latest.result.reason)}`) : text("none stored", true)],
        ["A month after the latest", latest ? m(latest, "from_breakout_21_ret", "pct") : text("none stored", true)],
      ];
    }
    case "vs_market": {
      const w = r.vs_market.windows;
      const beat = (n: string): Shown => {
        const t = w[n];
        return t && t.total ? text(`${t.counts.beat ?? 0} of ${t.total}`) : text("no complete window stored", true);
      };
      return [
        ["Beat the Nifty, a month after results", beat("21")],
        ["Beat the Nifty, three months after", beat("63")],
        ["Against the average stock", text("not computed: needs every NSE stock's daily prices", true)],
      ];
    }
    case "valuation": {
      const v = r.valuation;
      const a = v.latest;
      if (!a) return [["Latest release", text(noResults(held), true)]];
      return [
        ["Latest release", text(subject(a.result.subject))],
        ["Price", joined(m(a, "price", "rupees"), text("on"), m(a, "price_date", "date"))],
        ["P/E", m(a, "pe", "ratio1")],
        ["P/E against its own median", m(a, "pe_vs_own_median", "times")],
        ["P/B", unlessBank(a, "pb", "ratio2")],
        ["EV/EBITDA", unlessBank(a, "ev_ebitda", "ratio1")],
        ["Market value", m(a, "market_value", "crore")],
        ["Releases with a P/E", text(`${v.with_a_pe} of ${v.of}`)],
      ];
    }
    case "balance_sheet": {
      const a = r.balance_sheet.latest;
      if (!a) return [["Latest release", text(noResults(held), true)]];
      return [
        ["Latest release", text(subject(a.result.subject))],
        ["Borrowings to equity", unlessBank(a, "de", "ratio2")],
        ["Free cash flow, year to date", unlessBank(a, "fcf", "crore")],
        ["Operating cash against profit", unlessBank(a, "ocf_vs_pat", "pct_unsigned")],
        ["Receivables against sales", unlessBank(a, "receivables_gap", "pts")],
        ["Goodwill, share of assets", unlessBank(a, "goodwill_share", "pct_unsigned")],
      ];
    }
    case "risks_news": {
      const k = r.risks_news;
      const flag = k.flags.at(-1);
      const actions = k.corporate_actions.slice(0, 4).map((c) => {
        const ratio = c.ratio_num && c.ratio_den ? ` ${c.ratio_num}:${c.ratio_den}` : "";
        return `${date(c.ex_date)} ${c.kind}${ratio}`;
      });
      return [
        ["Latest window", flag ? joined(text(`${flag.result.code ?? statusWords(flag.result.status, flag.result.reason)} ·`), m(flag, "window_from", "date"), text("to"), m(flag, "window_to", "date")) : text("no window checked", true)],
        ["News items stored", k.news.length ? text(String(k.news.length)) : text(held ? `none; ${coverage(held.news, held)}` : "none stored", true)],
        ["Corporate actions", actions.length ? text(actions.join("; ")) : text(held ? `none held; ${coverage(held.corporate_actions, held)}` : "none stored", true)],
      ];
    }
  }
}

function cardRule(r: Report, card: CardId): string | null {
  if (card === "price_reaction") return `Counted: ${r.price_reaction.tally.rule}. Next-day moves under 2% count as barely moved.`;
  if (card === "vs_market") return `Counted: ${r.vs_market.windows["21"]?.rule ?? "complete windows only"}.`;
  if (card === "results_quality") {
    const latest = r.results_quality.latest;
    const q = latest?.result.subject_date;
    return q && !notReported(latest) ? `Figures for ${quarter(q)} against the same quarter a year before, as filed.` : null;
  }
  return null;
}
