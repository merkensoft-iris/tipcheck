// Card 5's words, on made-up cards: the stock beside the Nifty, its sector, the average and the
// median stock, the counts behind the average, and every way a part of it can be missing.
import { test } from "node:test";
import assert from "node:assert/strict";
import { load } from "./helpers.mjs";

const { marketFacts, marketFinding, marketGaps, marketRule } = await load("src/renderer/market.js");

const num = (value) => ({ value, text: null, status: "ok", reason: null });
const str = (text) => ({ value: null, text, status: "ok", reason: null });
const gap = (status, reason) => ({ value: null, text: null, status, reason });
const window = (w, ret, others) => Object.fromEntries([[`fwd${w}_ret`, num(ret)], ...Object.entries(others).flatMap(([k, v]) => [[`fwd${w}_${k}`, num(v)], [`fwd${w}_x_${k}`, num(ret - v)]])]);
const without = (w, names, why) => Object.fromEntries(names.flatMap((k) => [[`fwd${w}_${k}`, why], [`fwd${w}_x_${k}`, why]]));
const MONTH = { ...window(21, 3.2, { nb: 1, sec: 4, avg: 1.3, med: -0.6 }), fwd21_avg_stocks: num(1791), fwd21_avg_unexplained: num(3), fwd21_avg_under_1: num(12) };
const QUARTER = window(63, -1, { nb: 2, sec: 1.5, avg: 4.3, med: 0.2 });
const answer = (measures) => ({ result: { subject: "release/2026-06-30/C", subject_date: "2026-06-30", status: "ok", reason: null }, measures: { fwd_bought: str("2026-07-30"), sector_index: str("Nifty IT"), ...measures } });
const tally = (beat, total) => ({ counts: { beat }, total, rule: "complete windows only" });
const four = (nb, sec, avg, med) => ({ nb, sec, avg, med });
const none = tally(0, 0);
const card = (over) => {
  const against = over.against ?? { 21: four(tally(12, 30), tally(10, 30), tally(14, 30), tally(16, 30)), 63: four(tally(11, 29), tally(9, 29), tally(12, 29), tally(15, 29)) };
  return { windows: { 21: against[21].nb, 63: against[63].nb }, against, latest: null, followed: null, app: 30, studies: 0, gaps: [], run: null, meant_before: {}, ...over };
};
const facts = (c) => Object.fromEntries(marketFacts(c));

test("the stock is shown beside the Nifty, its sector, the average and the median, over the same days", () => {
  const c = card({ followed: answer({ ...MONTH, ...QUARTER }) });
  assert.equal(marketFinding(c).text, "Beat NIFTYBEES (the Nifty 50 fund) a month after its results 12 of 30 times, its sector 10 of 30 and the average stock 14 of 30.");
  assert.deepEqual(marketFacts(c).map(([label, shown]) => `${label}: ${shown.text}`), [
    "Latest result followed: Apr–Jun 2026, consolidated, bought at the close of 30 Jul 2026",
    "The stock: +3.2% in a month, −1.0% in three",
    "NIFTYBEES (the Nifty 50 fund): +1.0% in a month (the stock +2.2 pts), +2.0% in three (the stock −3.0 pts)",
    "Its sector, Nifty IT: +4.0% in a month (the stock −0.8 pts), +1.5% in three (the stock −2.5 pts)",
    "The average stock: +1.3% in a month (the stock +1.9 pts), +4.3% in three (the stock −5.3 pts)",
    "The median stock: −0.6% in a month (the stock +3.8 pts), +0.2% in three (the stock −1.2 pts)",
    "Beat NIFTYBEES (the Nifty 50 fund), a month after results: 12 of 30",
    "Beat NIFTYBEES (the Nifty 50 fund), three months after: 11 of 29",
    "Beat its sector: 10 of 30 a month after, 9 of 29 three months after",
    "Beat the average stock: 14 of 30 a month after, 12 of 29 three months after",
    "Beat the median stock: 16 of 30 a month after, 15 of 29 three months after",
  ]);
  assert.ok(marketFacts(c).every(([, shown]) => !shown.missing));
  assert.equal(marketRule(c), "Average of 1,791 stocks. 3 left out: a price jump NSE's lists do not explain. 12 left out: under ₹1 on the buying day. The median is the stock in the middle. Counted: complete windows only.");
  assert.deepEqual(marketGaps(c), []);
});

test("without the market file the average says why, and the Nifty and the sector stand", () => {
  const why = gap("unavailable", "NSE's daily files for the whole market are not loaded on this computer");
  const measures = { ...window(21, 3.2, { nb: 1, sec: 4 }), ...without(21, ["avg", "med"], why), ...window(63, -1, { nb: 2, sec: 1.5 }), ...without(63, ["avg", "med"], why) };
  const c = card({ followed: answer(measures), against: { 21: four(tally(12, 30), tally(10, 30), none, none), 63: four(tally(11, 29), tally(9, 29), none, none) } });
  const shown = facts(c);
  for (const name of ["The average stock", "The median stock"]) assert.deepEqual(shown[name], { text: "unavailable: NSE's daily files for the whole market are not loaded on this computer", missing: true });
  assert.equal(shown["NIFTYBEES (the Nifty 50 fund)"].missing, false);
  assert.match(shown["Its sector, Nifty IT"].text, /^\+4\.0% in a month/);
  assert.deepEqual(shown["Beat the average stock"], { text: "no complete window stored", missing: true });
  assert.equal(marketFinding(c).text, "Beat NIFTYBEES (the Nifty 50 fund) a month after its results 12 of 30 times, its sector 10 of 30.");
  assert.equal(marketRule(c), "Counted: complete windows only.");
});

test("three months not over yet is said once, and a gap of one row's own stays in that row", () => {
  const recent = gap("too_recent", "needs 63 sessions after 2026-07-30, and 40 are in");
  const early = card({ followed: answer({ ...MONTH, fwd63_ret: recent, ...without(63, ["nb", "sec", "avg", "med"], recent) }) });
  assert.equal(facts(early)["The stock"].text, "+3.2% in a month; three months: too recent: needs 63 sessions after 2026-07-30, and 40 are in");
  assert.equal(facts(early)["NIFTYBEES (the Nifty 50 fund)"].text, "+1.0% in a month (the stock +2.2 pts)");
  const ends = gap("unavailable", "NSE's daily files held here end on 2026-09-15, before 63 sessions had passed");
  const short = card({ followed: answer({ ...MONTH, ...QUARTER, ...without(63, ["avg", "med"], ends) }) });
  assert.match(facts(short)["The average stock"].text, /^\+1\.3% in a month \(the stock \+1\.9 pts\); three months: unavailable: NSE's daily files held here end on 2026-09-15/);
  assert.match(facts(short)["NIFTYBEES (the Nifty 50 fund)"].text, /in three/);
});

test("a company with no sector index says so, and a study's answer does not pretend to an average", () => {
  const no = gap("not_applicable", "no NSE index of its whole sector, Capital Goods, is followed here");
  const c = card({ followed: answer({ ...MONTH, ...without(21, ["sec"], no), sector_index: undefined }) });
  assert.deepEqual(facts(c)["Its sector"], { text: "not applicable: no NSE index of its whole sector, Capital Goods, is followed here", missing: true });
  const study = card({ followed: answer({ ...window(21, 3.2, { nb: 1, sec: 4 }), fwd_bought: undefined, sector_index: undefined }), app: 4, studies: 2 });
  assert.equal(facts(study)["The average stock"].text, "not measured by the studies");
  assert.equal(facts(study)["Latest result followed"].text, "Apr–Jun 2026, consolidated");
  assert.deepEqual(marketGaps(study), ["2 results of 6 still have the studies' answer: no average stock, and a sector made of its stocks' average, not NSE's index."]);
});

test("results missing for one reason are one sentence, and too few are called too few", () => {
  const release = (day, status, reason) => ({ subject: `release/${day}/C`, subject_date: day, status, reason });
  const start = "the prices held for this company start on 2026-07-01";
  const c = card({
    against: { 21: four(tally(1, 2), none, none, none), 63: four(none, none, none, none) },
    gaps: [release("2025-12-31", "before_price_history", start), release("2026-03-31", "before_price_history", start), release("2026-09-30", "too_recent", "needs 21 sessions after 2026-12-16, and 9 are in")],
  });
  assert.deepEqual(marketGaps(c), [
    "2 results followed for a month — too few to say anything about this stock's habit.",
    "Before price history — 2 results, Oct–Dec 2025, consolidated to Jan–Mar 2026, consolidated: the prices held for this company start on 2026-07-01.",
    "Too recent — Jul–Sep 2026, consolidated: needs 21 sessions after 2026-12-16, and 9 are in.",
  ]);
  assert.deepEqual(facts(c)["Latest result followed"], { text: "none for a full month", missing: true });
  assert.deepEqual(marketFinding(card({ against: { 21: four(none, none, none, none), 63: four(none, none, none, none) } })), { text: "No complete month after results stored.", missing: true });
});
