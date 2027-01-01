// "Pull the data" for the chosen company: one row per kind of data, in the design board's order, each
// saying what the store really holds, where it came from and what is missing. Only day prices can be
// pulled today, so only their row has a button; the rest say so. Nothing here is a made-up progress
// or a made-up "done": a pull says what it is doing and for how long, then what it did, in words.
//
// The page asks main to pull a company's prices and is answered with what happened. It never holds
// the Upstox token; it only knows, from UpstoxState, whether there is a sign-in.

import type { Answer, AppState, Bridge, BenchmarkPull, Held, HeldSpan, PriceRefresh, Pulled, ReportView, UpstoxState } from "../shared/api.js";
import { date, statusWords } from "./format.js";
import { beforePrices, coverage, n, newsGap, newsWindow, plural, sentence } from "./gaps.js";
import { istWhen } from "./signin.js";

type El = <K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string) => HTMLElementTagNameMap[K];

export interface PullHooks {
  el: El;
  track<T>(work: Promise<T>): Promise<T>;
  /** Read the company's report and what is held again, if it is still the one on screen. */
  reload(companyId: number): void;
}

export interface Pull {
  /** Draw the screen for a company, or nothing at all. */
  show(shown: { view: ReportView; held: Answer<Held> } | null): void;
  /** The engine's state changed: a pull needs it running and its store ready. */
  setApp(state: AppState): void;
}

type Run =
  | { state: "running"; since: number }
  | { state: "done"; result: Pulled }
  | { state: "failed"; error: string; reason: string | null };

type Mark = "ok" | "part" | "run" | "q";
const MARKS: Record<Mark, string> = { ok: "✓", part: "!", run: "", q: "" };

interface Row {
  id: string;
  title: string;
  mark: Mark;
  /** Who it comes from and where it stands, at the right. */
  stands: string;
  said: (string | HTMLElement)[];
  gaps: string[];
  action?: HTMLElement;
}

const NO_REFRESH = "From the seed; the app cannot refresh it yet.";

export function mountPull(doc: Document, bridge: Bridge, { el, track, reload }: PullHooks): Pull {
  const box = doc.getElementById("pull") as HTMLElement;
  const dataTo = doc.getElementById("data-to") as HTMLElement;
  let shown: { view: ReportView; held: Answer<Held> } | null = null;
  let app: AppState | null = null;
  let upstox: UpstoxState | null = null;
  let logOpen = false;
  // What happened to each company's pull while this window is open, so that leaving for another
  // company and coming back shows it still running, or how it ended.
  const runs = new Map<number, Run & { name: string }>();
  const running = () => [...runs].find(([, run]) => run.state === "running");

  async function pull(companyId: number, name: string): Promise<void> {
    if (running()) return; // one at a time: a second click asks nothing
    runs.set(companyId, { state: "running", since: Date.now(), name });
    const timer = setInterval(tick, 1000);
    render();
    const answer = await bridge.pullPrices(companyId).catch(() => ({ ok: false, error: "internal", reason: null }) as const);
    clearInterval(timer);
    runs.set(companyId, answer.ok ? { state: "done", result: answer.data, name } : { state: "failed", error: answer.error, reason: answer.reason, name });
    render();
    reload(companyId);
  }

  function tick(): void {
    const run = running()?.[1];
    const clock = box.querySelector(".elapsed");
    if (run?.state === "running" && clock) clock.textContent = elapsed(run.since);
  }

  function render(): void {
    dataTo.textContent = shown?.held.ok ? topBar(shown.held.data, upstox) : "";
    box.hidden = shown === null;
    if (!shown) return;
    const { view, held } = shown;
    const head = el("div", "pull-top");
    const title = el("div");
    title.append(el("div", "label", "Pull the data for"), el("h2", "", view.company.display_name));
    head.append(title);
    box.replaceChildren(head);
    box.append(
      el(
        "p",
        "banner",
        "New prices do not change the report below by themselves. How price took past results (card 2), breakouts and base (card 4) and against the market (card 5) read them the next time you run the checks; the other cards' answers stay as they were stored. A refreshed price is not a refreshed report.",
      ),
    );
    if (!held.ok) {
      box.append(el("p", "na", `Could not read what is held: ${statusWords(held.error, held.reason)}`));
      return;
    }
    const steps = el("div", "steps");
    for (const row of rows(view, held.data)) steps.append(drawRow(row));
    box.append(steps, foot(held.data));
  }

  function drawRow(row: Row): HTMLElement {
    const line = el("div", `stp${row.mark === "part" ? " amber" : ""}`);
    line.dataset.kind = row.id;
    const words = el("div");
    words.append(el("b", "", row.title));
    for (const said of row.said) {
      if (typeof said === "string") words.append(el("div", "d", said));
      else words.append(said);
    }
    for (const gap of row.gaps) words.append(el("div", "d na", gap));
    const right = el("div", "s", row.stands);
    if (row.action) right.append(row.action);
    const mark = el("span", `ico ${row.mark}`, MARKS[row.mark]);
    mark.setAttribute("aria-hidden", "true");
    line.append(mark, words, right);
    return line;
  }

  function foot(held: Held): HTMLElement {
    const line = el("div", "pull-foot");
    const folder = held.prices.instrument_key?.replace(/[| ]/g, "_");
    line.append(
      el("span", "note", `Kept on this computer, in TipCheck's data folder: tipcheck.sqlite${folder ? `, and each Upstox answer in raw/upstox/day/${folder}/, or a folder beside it for the comparison prices` : ""}. Nothing is uploaded; only Upstox is asked.`),
    );
    const log = el("details", "log");
    log.append(el("summary", "", "Show log"));
    const pre = el("pre");
    log.append(pre);
    log.addEventListener("toggle", () => {
      logOpen = log.open;
      if (log.open) void track(bridge.logs()).then((lines) => (pre.textContent = lines.slice(-60).join("\n")));
    });
    log.open = logOpen;
    line.append(log);
    return line;
  }

  // --- the rows, in the board's order --------------------------------------------------------------

  function rows(view: ReportView, held: Held): Row[] {
    return [identity(view, held), results(held), shareholding(held), actions(view, held), news(view, held), prices(view, held), comparison(held), dataChecks()];
  }

  function prices(view: ReportView, held: Held): Row {
    const id = view.company.company_id;
    const p = held.prices;
    const run = runs.get(id);
    const other = running();
    const said: Row["said"] = [];
    const gaps: string[] = [];
    if (p.count > 0) {
      said.push(`${plural(p.count, "day")} of prices held, ${span(p)}. Last fetched ${when(p.fetched_at)}.`);
      said.push(`Complete to ${date(p.last)}. A day's price is final only from 20:00 IST, so a later day is left out until then.`);
    }
    const missing = p.count === 0;
    if (p.instrument_key === null) gaps.push(failureWords("no_current_isin", null));
    else if (upstox && upstox.phase !== "signed_in") gaps.push(signedOutWords(p, upstox));
    else if (missing) gaps.push("No price history for this company yet: pull it.");
    // A failed try is remembered by the store, so it is still said after a restart; while this
    // window has just said the same in more words, once is enough.
    const failedTry = p.last_try && !["content", "unchanged"].includes(p.last_try.outcome) ? p.last_try : null;
    if (failedTry && run?.state !== "running" && !(run?.state === "failed" && run.error.startsWith("prices_"))) {
      gaps.push(`The last try, ${when(failedTry.fetched_at)}, brought nothing: ${tryWords(failedTry.detail)}.${missing ? "" : " The prices held are from your last download."}`);
    } else if (p.last_try?.outcome === "unchanged") {
      said.push(`Last asked ${when(p.last_try.fetched_at)}: nothing new.`);
    }
    for (const o of p.others) {
      if (o.count === 0) continue;
      const isin = o.instrument_key.replace("NSE_EQ|", "");
      const what = o.vendor === "nse_bhavcopy" ? `unadjusted prices from NSE's daily files (${isin})` : `prices under the earlier ISIN ${isin}, kept as a history of its own`;
      said.push(`Also held: ${plural(o.count, "day")} of ${what}, ${span(o)}.`);
    }
    gaps.push(...beforePrices(view));

    let mark: Mark = missing || failedTry ? "part" : "ok";
    let stands = missing ? "Upstox · none yet" : `Upstox · to ${date(p.last)}`;
    if (failedTry) stands = "Upstox · last try failed";
    if (run?.state === "running") {
      mark = "run";
      stands = "Upstox · running";
      const line = el("div", "d", `Downloading day candles from Upstox, one request at a time: ${listed(["this company", ...held.pulls.map((p) => p.name)])}, in that order… `);
      line.append(el("span", "elapsed", elapsed(run.since)));
      said.push(line, `This can take some minutes: at most ${3 * (1 + held.pulls.length)} requests, each with 30 seconds to answer. You can look at another company meanwhile.`);
    } else if (run) {
      const outcome = el("div", `d outcome${run.state === "failed" ? " bad" : ""}`, run.state === "done" ? outcomeWords(run.result) : failureWords(run.error, run.reason));
      outcome.setAttribute("role", "status");
      said.push(outcome);
      if (run.state === "failed" || run.result.benchmarks.some((b) => b.state === "failed")) mark = "part";
      for (const words of run.state === "done" ? run.result.benchmarks.map(benchmarkWords) : [`Not asked for: ${listed(held.pulls.map((p) => p.name))}.`]) {
        const line = el("div", "d with", words);
        line.setAttribute("role", "status");
        said.push(line);
      }
    }

    if (run?.state !== "running") {
      said.push(`${missing ? "Pull prices" : "Refresh prices"} fetches, one after another: this company's day prices, ${listed(held.pulls.map((h) => h.name))}. One that is already complete is not asked for again, and the first that fails ends it.`);
      if (held.no_sector_index) said.push(`No sector index is fetched: ${held.no_sector_index}.`);
    }

    const button = el("button", "primary", missing ? "Pull prices" : "Refresh prices");
    button.type = "button";
    const engine = app?.sidecar === "running" && app.store?.state === "ready";
    button.disabled = Boolean(other) || !engine || p.instrument_key === null;
    if (other && other[0] !== id) said.push(`${other[1].name}'s prices are being pulled; this can start when that ends.`);
    else if (!engine) gaps.push(failureWords("store_preparing", null));
    button.addEventListener("click", () => void pull(id, view.company.display_name));
    return { id: "prices", title: "Daily prices", mark, stands, said, gaps, action: button };
  }

  bridge.upstox.onState((state) => {
    upstox = state;
    render();
  });
  void track(bridge.upstox.state()).then((state) => {
    upstox = state;
    render();
  });

  return {
    show(next) {
      shown = next;
      render();
    },
    setApp(state) {
      app = state;
      render();
    },
  };
}

// --- the rows the app can only read ------------------------------------------------------------------

function identity(view: ReportView, held: Held): Row {
  const isins = view.aliases.filter((a) => a.kind === "isin");
  const current = held.prices.instrument_key?.replace("NSE_EQ|", "") ?? null;
  const earlier = isins.filter((a) => a.valid_to !== null && a.value !== current);
  const symbols = view.aliases.filter((a) => a.kind === "nse_symbol").map((a) => a.value);
  const said = [`${symbols.length ? `Symbol ${symbols.join(", ")}` : "No symbol held"}; ${current ? `ISIN ${current}` : "no current ISIN"}.`];
  if (earlier.length && current) {
    const were = earlier.map((a) => `${a.value} until ${date(a.valid_to)}`).join(", ");
    said.push(`ISIN changed ${earlier.length === 1 ? "once" : `${earlier.length} times`} (${were}). Upstox is asked for the current one only.`);
  }
  return {
    id: "identity",
    title: "Company identity",
    mark: current ? "ok" : "part",
    stands: "NSE · from the seed",
    said,
    gaps: current ? [] : ["The store has no current ISIN for this company."],
  };
}

function results(held: Held): Row {
  const r = held.results;
  return filings("results", "Results filings (XBRL)", held, r, "results filing");
}

function shareholding(held: Held): Row {
  return filings("shareholding", "Shareholding filings", held, held.shareholding, "shareholding filing");
}

function filings(id: string, title: string, held: Held, kind: Held["results"], what: string): Row {
  if (kind.count === 0) return none(id, title, `No ${what} held for this company; ${coverage(kind, held)}.`);
  return {
    id,
    title,
    mark: kind.no_file ? "part" : "ok",
    stands: kind.no_file ? "NSE · partial" : "NSE · from the seed",
    said: [`${plural(kind.count, what)} held, for periods ${span(kind)}. Last fetched ${when(kind.fetched_at)}. ${NO_REFRESH}`],
    gaps: kind.no_file ? [`${n(kind.no_file)} of them ${kind.no_file === 1 ? "was" : "were"} listed with no file to read, so ${kind.no_file === 1 ? "it has" : "they have"} no figures.`] : [],
  };
}

const ACTION_WORDS: Record<string, string> = { isin_change: "ISIN change" };

function actions(view: ReportView, held: Held): Row {
  const kind = held.corporate_actions;
  const title = "Splits and bonuses";
  if (kind.count === 0) return none("corporate_actions", title, `None held for this company; ${coverage(kind, held)}, so this does not mean there were none.`);
  const found = view.report.risks_news.corporate_actions.map((c) => {
    const ratio = c.ratio_num && c.ratio_den ? ` ${c.ratio_num}:${c.ratio_den}` : "";
    return `${ACTION_WORDS[c.kind] ?? c.kind}${ratio}, ${date(c.ex_date)}${c.detail ? ` (${c.detail})` : ""}`;
  });
  return {
    id: "corporate_actions",
    title,
    mark: "ok",
    stands: "NSE · from the seed",
    said: [`${n(kind.count)} held: ${found.join("; ")}. Last fetched ${when(kind.fetched_at)}. ${NO_REFRESH}`],
    gaps: [],
  };
}

function news(view: ReportView, held: Held): Row {
  const kind = held.news;
  const said = kind.count
    ? [`${plural(kind.count, "item")} held, ${span(kind)}. Last fetched ${when(kind.fetched_at)}. ${NO_REFRESH}`]
    : [`No item held for this company; ${coverage(kind, held)}. ${NO_REFRESH}`];
  return {
    id: "news",
    title: "Company announcements and news",
    mark: "part",
    stands: kind.count || newsWindow(view) ? "NSE · partial" : "NSE · none held",
    said,
    gaps: [newsGap(view)],
  };
}

function comparison(held: Held): Row {
  const found = held.pulls.map(({ route, name }) => ({ name, series: held.benchmarks[route] }));
  const all = found.every(({ series }) => series?.count);
  return {
    id: "comparison",
    title: "Comparison prices",
    mark: all ? "ok" : "part",
    stands: all ? "Upstox" : "Upstox · not all here",
    said: [
      ...found.map(({ name, series }) => (series?.count ? `${name}: ${plural(series.count, "day")} held, ${span(series)}. Last fetched ${when(series.fetched_at)}.` : `${name}: no prices held.`)),
      "These come with the company's own, in the same pull.",
    ],
    gaps: [
      ...(held.no_sector_index ? [`No sector index: ${held.no_sector_index}.`] : []),
      "The average and the median stock need NSE's whole-market daily files, which the app cannot load yet; cards 2 and 5 say when they are not here.",
    ],
  };
}

function dataChecks(): Row {
  return {
    id: "data_checks",
    title: "Data checks",
    mark: "q",
    stands: "not run by the app yet",
    said: ["No data check runs in the app yet, so nothing here is marked as checked. A pull does compare the last days held with Upstox's, and pulls the whole history again when they no longer agree."],
    gaps: [],
  };
}

const none = (id: string, title: string, gap: string): Row => ({ id, title, mark: "part", stands: "NSE · none held", said: [NO_REFRESH], gaps: [gap] });

// --- the words -----------------------------------------------------------------------------------------

export const span = (s: HeldSpan) => (s.first?.slice(0, 10) === s.last?.slice(0, 10) ? date(s.first) : `${date(s.first)} to ${date(s.last)}`);

/** "2026-12-24T21:00:00+05:30" -> "24 Dec 2026, 21:00 IST"; the seed's midnight is a date alone. */
export function when(iso: string | null): string {
  const m = /^\d{4}-\d{2}-\d{2}T(\d{2}:\d{2}):(\d{2})/.exec(iso ?? "");
  if (!m) return iso ? date(iso) : "at an unrecorded time";
  return m[1] === "00:00" && m[2] === "00" ? date(iso) : `${date(iso)}, ${m[1]} IST`;
}

const readable = (words: string) => words.replace(/\b\d{4}-\d{2}-\d{2}\b/g, (iso) => date(iso));

function elapsed(since: number): string {
  const seconds = Math.max(0, Math.round((Date.now() - since) / 1000));
  return seconds < 60 ? `${seconds} s so far` : `${Math.floor(seconds / 60)} min ${seconds % 60} s so far`;
}

/** A `source` row's detail without the request it was about, which the row above already says. */
function tryWords(detail: string | null): string {
  if (!detail) return "no reason was recorded";
  return readable(detail.replace(/^day candles [\d-]+ to [\d-]+, \d+ bars: /, "").replace(/; asked for [\d-]+ to [\d-]+$/, ""));
}

function signedOutWords(p: HeldSpan, upstox: UpstoxState): string {
  const ended = upstox.endedAt ? `Your Upstox session ended at ${istWhen(upstox.endedAt)}. ` : "";
  return p.count > 0
    ? `${ended}Prices from your last download, to ${date(p.last)}. Sign in to Upstox to refresh.`
    : `${ended}No price history for this company yet. Sign in to Upstox to pull it.`;
}

function topBar(held: Held, upstox: UpstoxState | null): string {
  const p = held.prices;
  if (upstox && upstox.phase !== "signed_in") return p.count > 0 ? `Prices from your last download, to ${date(p.last)}. Sign in to Upstox to refresh.` : "";
  return p.count > 0 ? `Prices to ${date(p.last)}` : "No prices yet";
}

export function outcomeWords(r: PriceRefresh): string {
  const volumes = r.volume_differences
    ? ` Upstox now gives another volume for ${plural(r.volume_differences, "day")} already held; the prices agree, so the held ones stay.`
    : "";
  const whole = `${plural(r.bars, "day")}, ${date(r.first_date)} to ${date(r.last_date)}`;
  switch (r.what) {
    case "first_pull":
      return `First pull: ${whole}.`;
    case "topped_up":
      return `Topped up with ${plural(r.bars_added, "day")}, to ${date(r.last_date)}.${volumes}`;
    case "repulled": {
      const why = (r.reason ?? "the days held no longer agree with Upstox's").replace(/, so the history was pulled again$/, "");
      return `The whole history was pulled again: ${whole}. Why: ${readable(why)}.`;
    }
    case "nothing_new":
      return `Nothing new: prices were already complete to ${date(r.last_date)}${r.checked_through > r.last_date ? `, and Upstox has no later day up to ${date(r.checked_through)}` : ""}.${volumes}`;
  }
}

/** "a", "a and b", "a, b and c". */
const listed = (names: string[]) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);

/** How one of the comparison prices ended: it came, it failed and why, or it was never asked for. */
export function benchmarkWords(b: BenchmarkPull): string {
  if (b.state === "came") return `${b.name}: ${outcomeWords(b.result)}`;
  if (b.state === "failed") return `${b.name} did not come: ${failureWords(b.error, b.reason, b.name)}`;
  return `${b.name}: not asked for, because the one before it did not come.`;
}

const LATER = "Nothing held was changed.";

/** What went wrong and what to do next; every error a pull can end in has its own words. */
export function failureWords(error: string, reason: string | null, whose = "this company"): string {
  const said = reason ? sentence(readable(reason)) : null;
  switch (error) {
    case "signed_out":
      return "You are signed out of Upstox. Sign in at the top right, then pull again.";
    case "session_ended":
      return `Your Upstox session ended${reason ? ` at ${istWhen(reason)}` : ""}: Upstox ends every session at 03:30 IST. Sign in again at the top right, then pull again.`;
    case "upstox_token_unusable":
    case "upstox_token_required":
      return "The Upstox sign-in is not one TipCheck can use. Sign out at the top right, sign in again, then pull again.";
    case "prices_token_refused":
      return `${said ?? "Upstox refused the sign-in"}. Sign out at the top right, sign in again, then pull again. ${LATER}`;
    case "prices_rate_limited":
      return `${said ?? "Upstox refused: too many requests"}. Wait some minutes before pulling again; Upstox can suspend access for asking too often. ${LATER}`;
    case "prices_unavailable":
      return `${said ?? "Upstox did not answer"}. Check the internet connection and pull again in a few minutes. ${LATER}`;
    case "prices_absent":
      return `${said ?? `Upstox has no prices for ${whose}`}. Pulling again will not help until Upstox has them. ${LATER}`;
    case "prices_refused":
    case "prices_malformed":
      return `${said ?? "Upstox's answer could not be used"}. Pull again later; if it says the same, TipCheck needs a fix. ${LATER}`;
    case "prices_short":
      return `Upstox's history is shorter than the one held, so the old prices were kept${reason ? ` (${readable(reason)})` : ""}. Pull again on another day.`;
    case "prices_overtaken":
      return "Another pull changed these prices first, so this one added nothing. The row shows what is held now.";
    case "prices_store":
      return `The store could not take the prices${reason ? `: ${reason}` : ""}. Restart TipCheck, then pull again.`;
    case "refresh_running":
      return `A pull for ${whose} is already running, from before. Wait a minute, then pull again: it will add what is missing, or say there is nothing new.`;
    case "refresh_timed_out":
      return "No answer in time, so TipCheck stopped waiting. The pull may still finish by itself. Wait a minute, then pull again: it will add what is missing, or say there is nothing new.";
    case "refresh_cut":
      return "TipCheck's engine stopped during the pull. A pull is kept whole or not at all. When the line at the top says the store is ready, pull again.";
    case "no_current_isin":
      return "TipCheck has no current ISIN for this company, so Upstox cannot be asked for its prices. Pulling cannot work until a later seed has one.";
    case "store_preparing":
    case "sidecar_unavailable":
      return "The store is not ready, so nothing can be pulled. When the line at the top says it is ready, pull again.";
    case "store_failed":
      return `The store could not be prepared${reason ? `: ${reason}` : ""}. Nothing can be pulled until it is; the line at the top says why.`;
    case "no_such_company":
      return "The store no longer has this company. Search for it again.";
    default:
      return `The pull failed inside TipCheck${reason ? ` (${reason})` : ""}. Pull again; if it says the same, the log below has more.`;
  }
}
