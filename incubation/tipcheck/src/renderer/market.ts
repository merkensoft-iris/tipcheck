// Card 5, against the market: its words. What the stock did after a result stands beside what the
// Nifty, its sector, the average stock and the median stock did over the very same days, then how
// often it beat each of them. The numbers are the check's own (`libraries/tipcheckchecks`) and the
// counts the store's (`read.card_vs_market`); nothing is worked out here, and nothing adds them up.

import type { Answered, MarketCard, MarketId, Tally } from "../shared/api.js";
import { date, measure, pct, pts, statusWords, subject, type Shown } from "./format.js";
import { n, plural, sentence, TOO_FEW } from "./gaps.js";

const text = (s: string, missing = false): Shown => ({ text: s, missing });
/** What stands for the Nifty, as the check and the pull name it: a fund that follows it, not the index. */
const NIFTY = "NIFTYBEES (the Nifty 50 fund)";
const MONTH = "21";
const QUARTER = "63";

const value = (a: Answered, name: string): number | null => (a.measures[name]?.status === "ok" ? a.measures[name].value : null);
const words = (a: Answered, name: string): string | null => a.measures[name]?.text ?? null;
const of = (t: Tally | undefined): string | null => (t?.total ? `${t.counts.beat ?? 0} of ${t.total}` : null);

export function marketFinding(c: MarketCard): Shown {
  const month = c.against[MONTH];
  const nifty = of(month?.nb);
  if (!nifty) return text("No complete month after results stored.", true);
  const also = ([["its sector", month?.sec], ["the average stock", month?.avg]] as const).flatMap(([name, t]) => (of(t) ? [`${name} ${of(t)}`] : []));
  return text(`Beat ${NIFTY} a month after its results ${nifty} times${also.length ? `, ${also.join(" and ")}` : ""}.`);
}

/** "+3.2% in a month, −1.0% in three", or why there is none. */
function stock(a: Answered): Shown {
  const quarter = measure(a.measures[`fwd${QUARTER}_ret`], "pct");
  return text(`${measure(a.measures[`fwd${MONTH}_ret`], "pct").text} in a month${quarter.missing ? `; three months: ${quarter.text}` : `, ${quarter.text} in three`}`);
}

/** The same for what it is read against, each with how the stock did beside it. */
function beside(a: Answered, market: MarketId): Shown {
  const side = (window: string): string | null => {
    const moved = value(a, `fwd${window}_${market}`);
    const less = value(a, `fwd${window}_x_${market}`);
    return moved === null || less === null ? null : `${pct(moved)} ${window === MONTH ? "in a month" : "in three"} (the stock ${pts(less)})`;
  };
  const month = side(MONTH);
  if (month === null) {
    const gap = a.measures[`fwd${MONTH}_${market}`];
    return gap && gap.status !== "ok" ? measure(gap) : text("not measured by the studies", true);
  }
  const quarter = side(QUARTER);
  if (quarter !== null) return text(`${month}, ${quarter}`);
  // Why three months is missing is said once, in the stock's own row, unless it is this row's alone.
  const gap = a.measures[`fwd${QUARTER}_${market}`];
  return text(value(a, `fwd${QUARTER}_ret`) !== null && gap && gap.status !== "ok" ? `${month}; three months: ${measure(gap).text}` : month);
}

export function marketFacts(c: MarketCard): [string, Shown][] {
  const a = c.followed;
  const both = (market: MarketId): Shown => {
    const said = ([[MONTH, "a month after"], [QUARTER, "three months after"]] as const).flatMap(([w, when]) => {
      const count = of(c.against[w]?.[market]);
      return count ? [`${count} ${when}`] : [];
    });
    return said.length ? text(said.join(", ")) : text("no complete window stored", true);
  };
  const beat = (window: string): Shown => {
    const count = of(c.against[window]?.nb);
    return count ? text(count) : text("no complete window stored", true);
  };
  const facts: [string, Shown][] = [];
  if (a) {
    const bought = words(a, "fwd_bought");
    const sector = words(a, "sector_index");
    facts.push(
      ["Latest result followed", text(`${subject(a.result.subject)}${bought ? `, bought at the close of ${date(bought)}` : ""}`)],
      ["The stock", stock(a)],
      [NIFTY, beside(a, "nb")],
      [sector ? `Its sector, ${sector}` : "Its sector", beside(a, "sec")],
      ["The average stock", beside(a, "avg")],
      ["The median stock", beside(a, "med")],
    );
  } else facts.push(["Latest result followed", text("none for a full month", true)]);
  facts.push(
    [`Beat ${NIFTY}, a month after results`, beat(MONTH)],
    [`Beat ${NIFTY}, three months after`, beat(QUARTER)],
    ["Beat its sector", both("sec")],
    ["Beat the average stock", both("avg")],
    ["Beat the median stock", both("med")],
  );
  return facts;
}

/** "Average of 1,791 stocks. 3 left out: a price jump NSE's lists do not explain." */
export function averageCounts(a: Answered | null): string | null {
  const stocks = a && value(a, `fwd${MONTH}_avg_stocks`);
  if (!a || stocks === null) return null;
  const said = [`Average of ${plural(stocks, "stock")}.`];
  const jumped = value(a, `fwd${MONTH}_avg_unexplained`);
  const tiny = value(a, `fwd${MONTH}_avg_under_1`);
  if (jumped) said.push(`${n(jumped)} left out: a price jump NSE's lists do not explain.`);
  if (tiny) said.push(`${n(tiny)} left out: under ₹1 on the buying day.`);
  return said.join(" ");
}

export function marketRule(c: MarketCard): string {
  const counts = averageCounts(c.followed);
  return `${counts ? `${counts} The median is the stock in the middle. ` : ""}Counted: ${c.windows[MONTH]?.rule ?? "complete windows only"}.`;
}

export function marketGaps(c: MarketCard): string[] {
  const said: string[] = [];
  const months = c.windows[MONTH]?.total ?? 0;
  if (months > 0 && months < TOO_FEW) said.push(`${plural(months, "result")} followed for a month — too few to say anything about this stock's habit.`);
  if (c.app > 0 && c.studies > 0) {
    said.push(`${plural(c.studies, "result")} of ${n(c.app + c.studies)} still ${c.studies === 1 ? "has" : "have"} the studies' answer: no average stock, and a sector made of its stocks' average, not NSE's index.`);
  }
  // Results missing for the same reason are one sentence, not one each.
  const groups = new Map<string, string[]>();
  for (const gap of c.gaps) {
    const why = `${sentence(statusWords(gap.status, null))}|${gap.reason ?? "no reason recorded"}`;
    groups.set(why, [...(groups.get(why) ?? []), subject(gap.subject)]);
  }
  for (const [why, which] of groups) {
    const [kind, reason] = why.split("|");
    said.push(`${kind} — ${which.length === 1 ? which[0] : `${plural(which.length, "result")}, ${which[0]} to ${which.at(-1)}`}: ${reason}.`);
  }
  return said;
}
