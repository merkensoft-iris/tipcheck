// Card 4, breakouts and base: its words, and the small chart of closes with the base and the breakout
// marked. The state is the check's own (`libraries/tipcheckchecks`); this page decides none of it. It
// is where the price stands, never what to do about it: the card says beside it that the studies
// found no edge in buying one. Lines and marks differ in shape and carry a label each, so the chart
// reads without colour.

import type { Answered, BreakoutChart, BreakoutsCard } from "../shared/api.js";
import { date, measure, pct, rupees, statusWords, type Kind, type Shown } from "./format.js";
import { plural, sentence, TOO_FEW } from "./gaps.js";

const text = (s: string, missing = false): Shown => ({ text: s, missing });
const m = (a: Answered | null | undefined, name: string, kind: Kind = "text"): Shown => measure(a?.measures[name], kind);
const val = (a: Answered, name: string) => a.measures[name]?.value ?? null;
const words = (a: Answered, name: string) => a.measures[name]?.text ?? null;
const money = (v: number | null) => (v === null ? "a price not recorded" : rupees(v));

/** What a breakout's own code reads as. */
export const OUTCOME: Record<string, string> = {
  held: "held for 20 sessions",
  not_held: "fell back within 20 sessions",
  open: "its 20 sessions are not over",
  series_ended: "the prices break off before its 20 sessions were over",
};

export function breakoutFinding(b: BreakoutsCard): Shown {
  const { state } = b;
  if (!state) return b.count ? text(`${plural(b.count, "breakout")} out of a base, ${b.held} held.`) : text("No breakout stored for this company.", true);
  const at = date(state.result.subject_date);
  const latest = b.breakouts.at(-1);
  switch (state.result.status === "ok" ? state.result.code : null) {
    case "in_base":
      return text(`In a base at the close of ${at}: between ${money(val(state, "range_bottom"))} and ${money(val(state, "range_top"))} since ${date(words(state, "range_start"))}.`);
    case "holding": {
      const seen = latest ? val(latest, "sessions_after") : null;
      const since = seen ? `not closed back at or under the old top in the ${plural(seen, "session")} since` : "no session has followed it yet";
      return text(`Broke out of a base on ${date(latest?.result.subject_date)}, past ${money(val(state, "range_top"))}, and ${since}. It is watched for 20.`);
    }
    case "fell_back":
      return text(`Broke out of a base on ${date(latest?.result.subject_date)} and fell back: closed at or under the old top of ${money(val(state, "range_top"))} on ${date(latest ? words(latest, "fail_date") : null)}.`);
    case "none":
      return text(`Not in a base at the close of ${at}, and no breakout in the 20 sessions before it.`);
    default:
      return text(`Where it stands is not read — ${statusWords(state.result.status, state.result.reason)}.`, true);
  }
}

export function breakoutFacts(b: BreakoutsCard): [string, Shown][] {
  const { state } = b;
  const latest = b.breakouts.at(-1);
  if (!state) {
    return [
      ["Breakouts out of a base", text(b.count ? `${b.count}, ${b.held} held` : "none stored", !b.count)],
      ["Latest", latest ? text(`${date(latest.result.subject_date)}: ${latest.result.code ?? statusWords(latest.result.status, latest.result.reason)}`) : text("none stored", true)],
      ["A month after the latest", latest ? m(latest, "from_breakout_21_ret", "pct") : text("none stored", true)],
    ];
  }
  const facts: [string, Shown][] = [];
  if (state.measures.range_top) {
    facts.push(
      [state.result.code === "in_base" ? "The base" : "The base it broke out of", text(`${date(words(state, "range_start"))} to ${date(words(state, "range_end"))}, ${plural(val(state, "range_sessions") ?? 0, "session")}`)],
      ["Its top and bottom", text(`${money(val(state, "range_top"))} and ${money(val(state, "range_bottom"))}, ${pct(val(state, "depth") ?? 0, { signed: false })} deep`)],
    );
  }
  if (latest) {
    facts.push(
      ["Latest breakout", text(`${date(latest.result.subject_date)}, close ${money(val(latest, "breakout_close"))}: ${OUTCOME[latest.result.code ?? ""] ?? latest.result.code ?? "not recorded"}`)],
      ["Its volume, against 50 days", m(latest, "volume_ratio_50d", "times")],
      ["Rose 5% within 20 sessions", m(latest, "rise_confirmed_5pct")],
      ["A month after it", m(latest, "from_breakout_21_ret", "pct")],
      ["Against the Nifty, same month", m(latest, "from_breakout_21_x_nb", "pts")],
      ["Against its sector", m(latest, "from_breakout_21_x_sec", "pts")],
    );
  } else facts.push(["Latest breakout", text("none since 2018 in the prices held", true)]);
  facts.push(["Held, since 2018", b.finished ? text(`${b.held} of ${b.finished}${b.open ? `; ${b.open} not over yet` : ""}`) : text(b.open ? `none is over yet; ${b.open} being watched` : "no breakout to count", true)]);
  if (b.earlier.count) facts.push(["Also stored from the studies", text(`${b.earlier.count}, ${b.earlier.held} held: before 2018, or not found in these prices`)]);
  return facts;
}

export function breakoutCount(b: BreakoutsCard): string {
  return b.state ? `${plural(b.count, "breakout")} since 2018` : plural(b.count, "breakout");
}

export function breakoutGaps(b: BreakoutsCard): string[] {
  const said: string[] = [];
  if (b.finished > 0 && b.finished < TOO_FEW) said.push(`${plural(b.finished, "breakout")} — too few to say anything about this stock's habit.`);
  if (b.state && b.run && b.run.status !== "done") said.push(`${sentence(b.run.reason ?? "the last run could not be finished")}, so this is where it stood on ${date(b.state.result.subject_date)}.`);
  return said;
}

/** The studies' plain answer on buying breakouts, with its sample size; null when they do not cover this stock. */
export function noEdge(b: BreakoutsCard): string | null {
  const line = b.no_edge;
  if (!line) return null;
  return `${line.statement} (${line.n === null ? "cases not counted" : plural(line.n, "case")}, ${line.universe ?? "universe not recorded"}).`;
}

export const BREAKOUT_RULE =
  "A base: 15 to 60 sessions within 12%, top to bottom. A breakout: the first close above its top. Held: no close back at or under that top in the next 20 sessions.";

// --- the chart -----------------------------------------------------------------------------------

const W = 320;
const H = 160;
const LEFT = 4;
const RIGHT = 316;
const TOP = 30;
const BOTTOM = 132;

/** The closes as a line, the base's top and bottom as a dashed and a dotted one, the breakout as a
 * ring and the close that fell back as a cross, each with its label. Null with nothing to draw. */
export function breakoutChart(doc: Document, chart: BreakoutChart | null): SVGElement | null {
  if (!chart || chart.closes.length < 2) return null;
  const { closes, base } = chart;
  const prices = closes.map((c) => c.close).concat(base ? [base.top, base.bottom] : []);
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  const x = (i: number) => LEFT + (i / (closes.length - 1)) * (RIGHT - LEFT);
  const y = (price: number) => (high === low ? (TOP + BOTTOM) / 2 : BOTTOM - ((price - low) / (high - low)) * (BOTTOM - TOP));
  const at = (day: string) => closes.findIndex((c) => c.day >= day);
  const node = (tag: string, attrs: Record<string, string | number>, label?: string) => {
    const made = doc.createElementNS("http://www.w3.org/2000/svg", tag) as SVGElement;
    for (const [key, value] of Object.entries(attrs)) made.setAttribute(key, typeof value === "number" ? String(Math.round(value * 10) / 10) : value);
    if (label !== undefined) made.textContent = label;
    return made;
  };
  const label = (cls: string, px: number, py: number, words: string, anchor = px > W * 0.66 ? "end" : px < W * 0.33 ? "start" : "middle") =>
    node("text", { class: cls, x: px, y: py, "text-anchor": anchor }, words);

  const first = closes[0];
  const last = closes[closes.length - 1];
  const said = [`Closes from ${date(first.day)} to ${date(last.day)}, the last at ${rupees(last.close)}`];
  const svg = node("svg", { class: "bo-chart", viewBox: `0 0 ${W} ${H}`, role: "img" });
  if (base) {
    const from = x(Math.max(0, at(base.start)));
    for (const [cls, price, word, dy] of [["top", base.top, "top", -4], ["bottom", base.bottom, "bottom", 11]] as const) {
      svg.append(node("line", { class: `base ${cls}`, x1: from, x2: RIGHT, y1: y(price), y2: y(price) }));
      svg.append(label(`lbl ${cls}`, from > W * 0.66 ? RIGHT : from, y(price) + dy, `${word} ${rupees(price)}`, from > W * 0.66 ? "end" : "start"));
    }
    said.push(`the base from ${date(base.start)} to ${date(base.end)}, top ${rupees(base.top)} and bottom ${rupees(base.bottom)}`);
  }
  svg.append(node("polyline", { class: "closes", points: closes.map((c, i) => `${x(i).toFixed(1)},${y(c.close).toFixed(1)}`).join(" ") }));
  const out = chart.breakout ? at(chart.breakout) : -1;
  if (out >= 0) {
    svg.append(node("circle", { class: "broke-out", cx: x(out), cy: y(closes[out].close), r: 4 }));
    svg.append(label("lbl broke-out", x(out), 9, `○ broke out ${date(closes[out].day)}`));
    said.push(`broke out on ${date(closes[out].day)}`);
  }
  const back = chart.fell_back ? at(chart.fell_back) : -1;
  if (back >= 0) {
    const [cx, cy] = [x(back), y(closes[back].close)];
    svg.append(node("path", { class: "fell-back", d: `M${(cx - 4).toFixed(1)} ${(cy - 4).toFixed(1)}l8 8m0 -8l-8 8` }));
    svg.append(label("lbl fell-back", cx, H - 2, `× fell back ${date(closes[back].day)}`));
    said.push(`fell back on ${date(closes[back].day)}`);
  } else {
    svg.append(node("text", { class: "lbl", x: LEFT, y: H - 2 }, date(first.day)));
    svg.append(node("text", { class: "lbl", x: RIGHT, y: H - 2, "text-anchor": "end" }, date(last.day)));
  }
  svg.setAttribute("aria-label", `${said.join("; ")}.`);
  return svg;
}
