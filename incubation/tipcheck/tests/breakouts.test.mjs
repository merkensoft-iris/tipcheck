// Card 4's words and chart, on made-up cards: one for every state the check can store, and the
// chart's marks, which must each have a shape and a label so that none rests on colour.
import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { load } from "./helpers.mjs";

const { breakoutChart, breakoutCount, breakoutFacts, breakoutFinding, breakoutGaps, noEdge } = await load("src/renderer/breakouts.js");
const doc = new JSDOM("").window.document;

const num = (value) => ({ value, text: null, status: "ok", reason: null });
const str = (text) => ({ value: null, text, status: "ok", reason: null });
const gap = (status, reason) => ({ value: null, text: null, status, reason });
const BASE = { range_start: str("2026-11-02"), range_end: str("2026-12-24"), range_sessions: num(38), range_top: num(99.5), range_bottom: num(95.5), depth: num(4.19) };
const answer = (code, measures = {}, over = {}) => ({ result: { subject: "company", subject_date: "2026-12-29", code, status: "ok", reason: null, ...over }, measures });
const broke = (code, measures = {}) => answer(code, { ...BASE, breakout_close: num(103), sessions_after: num(2), from_breakout_21_ret: gap("too_recent", "needs 21 sessions after it, and 2 are in"), ...measures }, { subject: "breakout/2026-12-25", subject_date: "2026-12-25" });
const card = (over) => ({ breakouts: [], count: 0, held: 0, finished: 0, open: 0, earlier: { count: 0, held: 0 }, state: null, chart: null, run: { status: "done", reason: null }, meant_before: {}, no_edge: null, ...over });

test("each state is one plain sentence, dated, with its levels", () => {
  const says = (over) => breakoutFinding(card(over));
  assert.equal(says({ state: answer("in_base", BASE) }).text, "In a base at the close of 29 Dec 2026: between ₹95.50 and ₹99.50 since 2 Nov 2026.");
  assert.equal(says({ state: answer("holding", BASE), breakouts: [broke("open")] }).text, "Broke out of a base on 25 Dec 2026, past ₹99.50, and not closed back at or under the old top in the 2 sessions since. It is watched for 20.");
  assert.match(says({ state: answer("holding", BASE), breakouts: [broke("open", { sessions_after: num(0) })] }).text, /and no session has followed it yet\./);
  assert.equal(says({ state: answer("fell_back", BASE), breakouts: [broke("open", { fail_date: str("2026-12-29") })] }).text, "Broke out of a base on 25 Dec 2026 and fell back: closed at or under the old top of ₹99.50 on 29 Dec 2026.");
  assert.equal(says({ state: answer("none") }).text, "Not in a base at the close of 29 Dec 2026, and no breakout in the 20 sessions before it.");
  const thin = says({ state: answer(null, {}, { status: "not_applicable", reason: "it trades too thinly for this check" }) });
  assert.deepEqual(thin, { text: "Where it stands is not read — not applicable: it trades too thinly for this check.", missing: true });
  assert.deepEqual(says({ count: 16, held: 6 }), { text: "16 breakouts out of a base, 6 held.", missing: false });
});

test("a breakout not over yet is counted neither way, and a gap keeps its kind", () => {
  const b = card({ state: answer("holding", BASE), breakouts: [broke("open")], count: 1, open: 1, earlier: { count: 15, held: 6 } });
  const facts = Object.fromEntries(breakoutFacts(b));
  assert.deepEqual(facts["Held, since 2018"], { text: "none is over yet; 1 being watched", missing: true });
  assert.equal(facts["A month after it"].text, "too recent: needs 21 sessions after it, and 2 are in");
  assert.match(facts["Also stored from the studies"].text, /^15, 6 held/);
  assert.equal(breakoutCount(b), "1 breakout since 2018");
  assert.equal(Object.fromEntries(breakoutFacts(card({ state: answer("none") })))["Latest breakout"].text, "none since 2018 in the prices held");
  const stale = card({ state: answer("none"), count: 2, finished: 2, run: { status: "cant_run", reason: "a split went ex on 2026-12-30, after the last price pull" } });
  assert.deepEqual(breakoutGaps(stale), [
    "2 breakouts — too few to say anything about this stock's habit.",
    "A split went ex on 2026-12-30, after the last price pull, so this is where it stood on 29 Dec 2026.",
  ]);
  assert.equal(noEdge(stale), null);
});

test("the chart marks each thing with a shape and a label of its own", () => {
  const closes = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25", "2026-12-28", "2026-12-29"].map((day, i) => ({ day, close: [96, 99, 97, 98, 103, 101, 99.5][i] }));
  const base = { start: "2026-12-21", end: "2026-12-24", top: 99.5, bottom: 95.5 };
  const svg = breakoutChart(doc, { closes, base, breakout: "2026-12-25", fell_back: "2026-12-29" });
  const labels = [...svg.querySelectorAll("text")].map((t) => t.textContent);
  assert.deepEqual(labels, ["top ₹99.50", "bottom ₹95.50", "○ broke out 25 Dec 2026", "× fell back 29 Dec 2026"]);
  assert.ok(svg.querySelector("line.base.top") && svg.querySelector("line.base.bottom") && svg.querySelector("circle.broke-out") && svg.querySelector("path.fell-back"));
  assert.equal(svg.querySelector("polyline").getAttribute("points").split(" ").length, 7);
  assert.equal(svg.getAttribute("role"), "img");
  assert.equal(svg.getAttribute("aria-label"), "Closes from 21 Dec 2026 to 29 Dec 2026, the last at ₹99.50; the base from 21 Dec 2026 to 24 Dec 2026, top ₹99.50 and bottom ₹95.50; broke out on 25 Dec 2026; fell back on 29 Dec 2026.");
  const plain = breakoutChart(doc, { closes, base: null, breakout: null, fell_back: null });
  assert.equal(plain.querySelectorAll("line, circle, path").length, 0);
  assert.equal(breakoutChart(doc, null), null);
  assert.equal(breakoutChart(doc, { closes: closes.slice(0, 1), base: null, breakout: null, fell_back: null }), null);
});

test("no two labels on the chart can touch, wherever the base and the breakout fall", () => {
  const days = Array.from({ length: 120 }, (_, i) => new Date(Date.UTC(2026, 0, 1 + i)).toISOString().slice(0, 10));
  const box = (t) => {
    const wide = t.textContent.length * 5.2; // 9px text, on the wide side
    const [x, y] = [Number(t.getAttribute("x")), Number(t.getAttribute("y"))];
    const left = { end: x - wide, middle: x - wide / 2 }[t.getAttribute("text-anchor")] ?? x;
    return { left, right: left + wide, top: y - 8, bottom: y + 2, words: t.textContent };
  };
  for (const start of [0, 20, 60, 100]) for (const out of [start + 15, 119]) for (const back of [null, 119]) {
    if (out > 119) continue;
    const closes = days.map((day, i) => ({ day, close: i === out ? 11010 : i > out ? 10990 : 10500 }));
    const svg = breakoutChart(doc, { closes, base: { start: days[start], end: days[out - 1], top: 11000, bottom: 10000 }, breakout: days[out], fell_back: back === null ? null : days[back] });
    const boxes = [...svg.querySelectorAll("text")].map(box);
    boxes.forEach((a, i) => {
      assert.ok(a.left >= 0 && a.right <= 320 && a.top >= 0 && a.bottom <= 160, `${a.words} is inside the chart (${start}, ${out})`);
      for (const b of boxes.slice(i + 1)) assert.ok(a.right < b.left || b.right < a.left || a.bottom < b.top || b.bottom < a.top, `${a.words} / ${b.words} (${start}, ${out})`);
    });
  }
});
