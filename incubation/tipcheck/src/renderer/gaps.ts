// What is missing, in words: each gap is named where it appears, with why and, when there is
// something to do about it, what. Every sentence here rests on a fact the store holds (a count, a
// stored status with its reason, a filing's own form) or on what this app does and does not do.
// Nothing is filled with a guess or a zero. The states nothing can detect yet are listed in the
// app's README, not written here.

import type { Answered, CardId, Held, HeldKind, ReportView } from "../shared/api.js";
import { date, statusWords, subject } from "./format.js";

/** Under this many, a count of past results says nothing about the stock's habit. */
export const TOO_FEW = 5;

export const n = (count: number) => count.toLocaleString("en-IN");
export const plural = (count: number, one: string, many = `${one}s`) => `${n(count)} ${count === 1 ? one : many}`;

/** "the store has some for 2 of its 1,004 companies": tells "none here" from "hardly any anywhere". */
export const coverage = (kind: HeldKind, held: Held) => `the store has some for ${n(kind.companies)} of its ${n(held.companies)} companies`;

/** A bank by its latest results filing's own form. */
export const isBank = (held: Held | null) => held?.results.format === "banking";

export const BANK_FIGURE = "not applicable: a bank";

/** Why a check that reads results filings has no stored answer. */
export function noResults(held: Held | null): string {
  if (!held) return "no results stored";
  if (held.results.count === 0) return `no results filing held for this company; ${coverage(held.results, held)}`;
  return `${plural(held.results.count, "results filing")} held, but this check has no answer from ${held.results.count === 1 ? "it" : "them"}`;
}

export function noShareholding(held: Held | null): string {
  if (!held) return "no shareholding filing stored";
  if (held.shareholding.count === 0) return `no shareholding filing held for this company; ${coverage(held.shareholding, held)}`;
  return `${plural(held.shareholding.count, "shareholding filing")} held, none for a quarter's end`;
}

/** The dates the stored news check covers, or null when the company has none. */
export function newsWindow(view: ReportView): { from: string; to: string } | null {
  const texts = (name: string) =>
    view.report.risks_news.flags.map((f) => f.measures[name]?.text).filter((t): t is string => Boolean(t)).sort();
  const from = texts("window_from")[0];
  const to = texts("window_to").at(-1);
  return from && to ? { from, to } : null;
}

export function newsGap(view: ReportView): string {
  const window = newsWindow(view);
  return window
    ? `News checked only from ${date(window.from)} to ${date(window.to)}. Results before that have no news check.`
    : "No news check is stored for this company, so none of its results has one.";
}

/** Results stored with no prices to follow them up, one sentence for each reason given. */
export function beforePrices(view: ReportView): string[] {
  const reasons = new Map<string, number>();
  for (const { result } of view.report.price_reaction.releases) {
    if (result.status !== "before_price_history") continue;
    const why = result.reason ?? "no reason recorded";
    reasons.set(why, (reasons.get(why) ?? 0) + 1);
  }
  return [...reasons].map(([why, count]) => `${plural(count, "older result")} can't be followed up: ${why}.`);
}

/**
 * Why the filing does not give this quarter's profit alone, or null when it does. The store says it
 * beside a figure worked out for showing as well as in place of one, and never of a filed figure.
 */
export function notReported(a: Answered): string | null {
  const profit = a.measures.profit;
  return profit?.status === "ok" || profit?.status === "not_in_filing" ? profit.reason : null;
}

/** The gaps a card names under its facts. */
export function cardGaps(view: ReportView, held: Held | null, card: CardId): string[] {
  const r = view.report;
  switch (card) {
    case "results_quality": {
      const a = r.results_quality.latest;
      const why = a && notReported(a);
      if (!why) return [];
      return a.measures.profit?.status === "ok"
        ? [`${sentence(why)}. The quarter's profit and revenue are worked out, to show only, so the quarter is not judged.`]
        : [`${sentence(why)}, so the quarter can't be judged.`];
    }
    case "price_reaction": {
      const said: string[] = [];
      const { tally, releases } = r.price_reaction;
      const judged = tally.total - (tally.counts["not judged"] ?? 0);
      if (tally.total > 0 && judged < TOO_FEW) {
        said.push(judged === 0 ? "No result judged yet — nothing to say about this stock's habit." : `${plural(judged, "result")} judged — too few to say anything about this stock's habit.`);
      }
      for (const { result } of releases) {
        if (result.status === "too_recent") said.push(`${sentence(statusWords("too_recent", null))} — ${subject(result.subject)}: ${result.reason ?? "no reason recorded"}.`);
      }
      return [...said, ...beforePrices(view)];
    }
    case "breakouts": {
      const { count } = r.breakouts;
      return count > 0 && count < TOO_FEW ? [`${plural(count, "breakout")} — too few to say anything about this stock's habit.`] : [];
    }
    case "vs_market": {
      const said: string[] = [];
      const months = r.vs_market.windows["21"]?.total ?? 0;
      if (months > 0 && months < TOO_FEW) said.push(`${plural(months, "result")} followed for a month — too few to say anything about this stock's habit.`);
      for (const gap of r.vs_market.gaps) said.push(`${sentence(statusWords(gap.status, null))} — ${subject(gap.subject)}: ${gap.reason ?? "no reason recorded"}.`);
      return said;
    }
    case "valuation":
      return isBank(held) ? ["A bank: P/B and EV/EBITDA are not computed for it."] : [];
    case "balance_sheet":
      return isBank(held) ? ["Banks' balance sheets don't compare with other companies'. The cash-flow and debt checks are not run for one."] : [];
    case "risks_news":
      return [newsGap(view)];
    default:
      return [];
  }
}

export const sentence = (words: string) => words.charAt(0).toUpperCase() + words.slice(1);
