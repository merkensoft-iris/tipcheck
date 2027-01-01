// Card 2, how price took past results: its words. How often the price went with a result, ignored it or
// went against it, then the latest result: the move on the first session that could answer it, beside
// what the Nifty, its sector, the average stock and the median stock did over the very same days. The
// numbers are the check's own (`libraries/tipcheckchecks`) and the counts the store's
// (`read.card_price_reaction`); nothing is worked out here but how many of those counted were judged.

import type { Answered, ReactionCard } from "../shared/api.js";
import { date, measure, pct, pts, statusWords, subject, type Shown } from "./format.js";
import { n, plural, sentence, TOO_FEW } from "./gaps.js";
import { averageOf, grouped, NIFTY } from "./market.js";

const text = (s: string, missing = false): Shown => ({ text: s, missing });
const value = (a: Answered, name: string): number | null => (a.measures[name]?.status === "ok" ? a.measures[name].value : null);
const words = (a: Answered, name: string): string | null => a.measures[name]?.text ?? null;

const TOOK: Record<string, string> = { followed: "with the results", ignored: "barely moved", opposed: "against the results" };

/** How many of the results counted are judged: one that was flat, or that nothing judges, is counted beside them. */
export const judged = (c: ReactionCard): number => c.tally.total - (c.tally.counts["not judged"] ?? 0);

export function reactionFinding(c: ReactionCard): Shown {
  const of = judged(c);
  if (!of) return text("No result judged for how the price took it.", true);
  const count = (code: string) => n(c.tally.counts[code] ?? 0);
  return text(`Of ${plural(of, "result")} judged, the price followed ${count("followed")}, ignored ${count("ignored")} and went against ${count("opposed")}.`);
}

/** "+3.2% on 9 Nov 2026: with the results", or why it is not judged. */
function took(a: Answered): Shown {
  const on = words(a, "reaction_session");
  const first = words(a, "first_session");
  const folded = on && first && first !== on ? `, the short session of ${date(first)} counted in` : "";
  const how = a.result.code ? TOOK[a.result.code] ?? a.result.code : `not judged, ${a.result.reason ?? "no reason recorded"}`;
  return text(`${measure(a.measures.reaction_return, "pct").text}${on ? ` on ${date(on)}${folded}` : ""}: ${how}`);
}

/** What one thing it is read against did over the same days, and the stock beside it. */
function beside(a: Answered, move: string, excess: string): Shown {
  const moved = value(a, move);
  if (moved === null) return a.measures[move] ? measure(a.measures[move]) : text("not measured by the studies", true);
  const less = value(a, excess);
  return text(`${pct(moved)}${less === null ? "" : ` (the stock ${pts(less)})`}`);
}

/** The opening, the five sessions and the run-up, as far as the prices go. */
function around(a: Answered): Shown {
  const said = ([["gap", "at the open"], ["reaction_5session", "over five sessions"], ["runup20", "in the 20 sessions before"]] as const).flatMap(([name, when]) => {
    const moved = value(a, name);
    return moved === null ? [] : [`${pct(moved)} ${when}`];
  });
  return said.length ? text(said.join(", ")) : text("not measured", true);
}

export function reactionFacts(c: ReactionCard): [string, Shown][] {
  const of = judged(c);
  const count = (code: string) => text(`${n(c.tally.counts[code] ?? 0)} of ${n(of)}`);
  const facts: [string, Shown][] = of
    ? [["Moved with the results", count("followed")], ["Barely moved", count("ignored")], ["Moved against them", count("opposed")]]
    : [["Results judged", text("none", true)]];
  const unjudged = c.tally.total - of;
  if (unjudged) facts.push(["Not judged", text(plural(unjudged, "more result"))]);
  const a = c.latest;
  if (!a) return facts;
  const released = words(a, "released_at");
  const way = words(a, "results_direction");
  const sector = words(a, "reaction_sector_index");
  return [
    ...facts,
    ["Latest result", text(`${subject(a.result.subject)}${way ? `, profit ${way === "flat" ? "about the same" : way}` : ""}${released ? `, released ${date(released)}` : ""}`)],
    ["The stock", took(a)],
    [NIFTY, beside(a, "market_move", "excess_vs_market")],
    sector
      ? [`Its sector, ${sector}`, beside(a, "sector_index_move", "excess_vs_sector_index")]
      : ["Its sector", a.measures.sector_index_move ? measure(a.measures.sector_index_move) : beside(a, "sector_move", "excess_vs_sector")],
    ["The average stock", beside(a, "average_move", "excess_vs_average")],
    ["The median stock", beside(a, "median_move", "excess_vs_median")],
    ["The stock about that day", around(a)],
  ];
}

export function reactionRule(c: ReactionCard): string {
  const a = c.latest;
  const counts = a && averageOf(value(a, "average_stocks"), value(a, "average_unexplained"), value(a, "average_under_1"), "the day before");
  return `${counts ? `${counts} The median is the stock in the middle. ` : ""}Counted: ${c.tally.rule}. A result that was flat, or that results quality did not judge, is not judged here. A move under 2% is barely moved.`;
}

/** The gaps the card names; a result before the prices start is said by `beforePrices`, as the prices row says it. */
export function reactionGaps(c: ReactionCard): string[] {
  const said: string[] = [];
  const of = judged(c);
  if (c.tally.total > 0 && of < TOO_FEW) {
    said.push(of === 0 ? "No result judged yet — nothing to say about this stock's habit." : `${plural(of, "result")} judged — too few to say anything about this stock's habit.`);
  }
  if (c.app > 0 && c.studies > 0) {
    said.push(`${plural(c.studies, "result")} of ${n(c.app + c.studies)} still ${c.studies === 1 ? "has" : "have"} the studies' answer: no average stock, and a sector made of its stocks' average, not NSE's index.`);
  }
  const lastJudged = [...c.releases].reverse().find((a) => a.result.status === "ok" && a.result.code);
  if (c.meant_before.line?.evidence_id.startsWith("pr-sector") && lastJudged?.measures.reaction_sector_index) {
    said.push("The studies measured the sector as the plain average of its stocks. Here it is NSE's index, so what such a finding has meant before is a near match, not the same measure.");
  }
  for (const { result } of c.releases) {
    if (result.status === "too_recent") said.push(`${sentence(statusWords("too_recent", null))} — ${subject(result.subject)}: ${result.reason ?? "no reason recorded"}.`);
  }
  const unjudged = c.releases.filter(({ result }) => result.status === "ok" && !result.code).map(({ result }) => ({ ...result, kind: "not judged" }));
  const other = c.releases.filter(({ result }) => !["ok", "too_recent", "before_price_history"].includes(result.status)).map(({ result }) => ({ ...result, kind: statusWords(result.status, null) }));
  return [...said, ...grouped([...unjudged, ...other])];
}
