// Card 2's words, on made-up cards: how the price took the results judged, the latest result beside the
// Nifty, its sector, the average and the median stock, and every way a part of it can be missing.
import { test } from "node:test";
import assert from "node:assert/strict";
import { load } from "./helpers.mjs";

const { reactionFacts, reactionFinding, reactionGaps, reactionRule } = await load("src/renderer/reaction.js");

const num = (value) => ({ value, text: null, status: "ok", reason: null });
const str = (text) => ({ value: null, text, status: "ok", reason: null });
const gap = (status, reason) => ({ value: null, text: null, status, reason });
const beside = (move, names) => Object.fromEntries(Object.entries(names).flatMap(([name, [excess, v]]) => [[name, num(v)], [excess, num(move - v)]]));
const MOVES = beside(3.2, { market_move: ["excess_vs_market", 0.2], sector_index_move: ["excess_vs_sector_index", 1.4], average_move: ["excess_vs_average", 0.5], median_move: ["excess_vs_median", -0.1] });
const release = (over = {}, measures = {}) => ({
  result: { subject: "release/2026-06-30/C", subject_date: "2026-06-30", status: "ok", code: "followed", reason: null, ...over },
  measures: {
    released_at: str("2026-07-30T18:05:00+05:30"), results_direction: str("up"), reaction_sector_index: str("Nifty IT"),
    first_session: str("2026-07-31"), reaction_session: str("2026-07-31"), reaction_return: num(3.2), ...MOVES,
    gap: num(1), reaction_5session: num(4.1), runup20: num(-2), average_stocks: num(1791), average_unexplained: num(3), average_under_1: num(12), ...measures,
  },
});
const card = (over = {}) => ({
  releases: [], tally: { counts: { followed: 12, ignored: 9, opposed: 7, "not judged": 2 }, total: 30, rule: "every priced release with a read" },
  latest: release(), app: 30, studies: 0, run: null, meant_before: { line: { evidence_id: "pr-base-rate" } }, ...over,
});
const facts = (c) => Object.fromEntries(reactionFacts(c));

test("the finding counts only the results judged, and the latest stands beside all four over the same days", () => {
  const c = card();
  assert.deepEqual(reactionFinding(c), { text: "Of 28 results judged, the price followed 12, ignored 9 and went against 7.", missing: false });
  assert.deepEqual(reactionFacts(c).map(([label, shown]) => `${label}: ${shown.text}`), [
    "Moved with the results: 12 of 28",
    "Barely moved: 9 of 28",
    "Moved against them: 7 of 28",
    "Not judged: 2 more results",
    "Latest result: Apr–Jun 2026, consolidated, profit up, released 30 Jul 2026",
    "The stock: +3.2% on 31 Jul 2026: with the results",
    "NIFTYBEES (the Nifty 50 fund): +0.2% (the stock +3.0 pts)",
    "Its sector, Nifty IT: +1.4% (the stock +1.8 pts)",
    "The average stock: +0.5% (the stock +2.7 pts)",
    "The median stock: −0.1% (the stock +3.3 pts)",
    "The stock about that day: +1.0% at the open, +4.1% over five sessions, −2.0% in the 20 sessions before",
  ]);
  assert.match(reactionRule(c), /^Average of 1,791 stocks\. 3 left out: a price jump NSE's lists do not explain\. 12 left out: under ₹1 the day before\. .* Counted: every priced release with a read\. .* A move under 2% is barely moved\.$/);
  assert.deepEqual(reactionGaps(c), []);
});

test("a result that was flat shows its move and why it is not judged", () => {
  const why = "profit was about the same, so there is no direction for the price to follow";
  const flat = release({ code: null, reason: why }, { results_direction: str("flat") });
  const c = card({ latest: flat, releases: [flat], tally: { counts: { "not judged": 1 }, total: 1, rule: "r" } });
  assert.deepEqual(reactionFinding(c), { text: "No result judged for how the price took it.", missing: true });
  assert.equal(facts(c)["The stock"].text, `+3.2% on 31 Jul 2026: not judged, ${why}`);
  assert.equal(facts(c)["Latest result"].text, "Apr–Jun 2026, consolidated, profit about the same, released 30 Jul 2026");
  assert.deepEqual(facts(c)["Results judged"], { text: "none", missing: true });
  assert.deepEqual(reactionGaps(c), [
    "No result judged yet — nothing to say about this stock's habit.",
    `Not judged — Apr–Jun 2026, consolidated: ${why}.`,
  ]);
});

test("a short session is said to be counted in, and the average for two sessions says why it is not there", () => {
  const no = gap("not_computed", "this reaction runs over 2 sessions, from 2026-11-06 to 2026-11-09, and the average stock is worked out for one");
  const c = card({ latest: release({}, { first_session: str("2026-11-08"), reaction_session: str("2026-11-09"), average_move: no, median_move: no, average_stocks: undefined }) });
  assert.equal(facts(c)["The stock"].text, "+3.2% on 9 Nov 2026, the short session of 8 Nov 2026 counted in: with the results");
  assert.match(facts(c)["The average stock"].text, /^not computed: this reaction runs over 2 sessions/);
  assert.match(reactionRule(c), /^Counted: /);
});

test("a market file without the one-session average, and a company with no sector index, say so", () => {
  const old = gap("unavailable", "market.sqlite was made before the average over 1 session was added; load NSE's daily files again");
  const none = gap("not_applicable", "no NSE index of its whole sector, Capital Goods, is followed here");
  const c = card({ latest: release({}, { average_move: old, excess_vs_average: old, sector_index_move: none, reaction_sector_index: undefined }) });
  assert.deepEqual(facts(c)["The average stock"], { text: "unavailable: market.sqlite was made before the average over 1 session was added; load NSE's daily files again", missing: true });
  assert.deepEqual(facts(c)["Its sector"], { text: "not applicable: no NSE index of its whole sector, Capital Goods, is followed here", missing: true });
});

test("a study's answer shows its own sector and no average, and says how many are left", () => {
  const study = release({}, { results_direction: undefined, reaction_sector_index: undefined, sector_index_move: undefined, excess_vs_sector_index: undefined,
    average_move: undefined, median_move: undefined, average_stocks: undefined, sector_move: num(0.7), excess_vs_market: undefined });
  const c = card({ latest: study, app: 4, studies: 1 });
  assert.equal(facts(c)["Its sector"].text, "+0.7%");
  assert.equal(facts(c)["NIFTYBEES (the Nifty 50 fund)"].text, "+0.2%");
  assert.deepEqual(facts(c)["The average stock"], { text: "not measured by the studies", missing: true });
  assert.deepEqual(reactionGaps(c), ["1 result of 5 still has the studies' answer: no average stock, and a sector made of its stocks' average, not NSE's index."]);
});

test("few results, results too recent and results missing for one reason are each said once", () => {
  const stopped = "the prices held for this company end on 2026-08-04 while the market's go on";
  const c = card({
    tally: { counts: { followed: 1, opposed: 1 }, total: 2, rule: "r" }, meant_before: { line: { evidence_id: "pr-sector-with" } },
    releases: [
      release(),
      release({ subject: "release/2025-09-30/C", status: "unavailable", code: null, reason: stopped }),
      release({ subject: "release/2025-12-31/C", status: "unavailable", code: null, reason: stopped }),
      release({ subject: "release/2026-09-30/C", status: "too_recent", code: null, reason: "no session yet" }),
    ],
  });
  assert.deepEqual(reactionGaps(c), [
    "2 results judged — too few to say anything about this stock's habit.",
    "The studies measured the sector as the plain average of its stocks. Here it is NSE's index, so what such a finding has meant before is a near match, not the same measure.",
    "Too recent — Jul–Sep 2026, consolidated: no session yet.",
    `Unavailable — 2 results, Jul–Sep 2025, consolidated to Oct–Dec 2025, consolidated: ${stopped}.`,
  ]);
});
