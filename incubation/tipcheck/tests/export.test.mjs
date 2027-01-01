// "Export a check" on a made-up company: the page's button, the file it makes, and main's end of it
// with a made-up save dialog. kept.test.mjs exports a real stored report.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { JSDOM } from "jsdom";
import { load, ROOT, tempDir } from "./helpers.mjs";
import { madeUpBridge, madeUpView } from "./fixtures/made-up-report.mjs";

const { mountApp } = await load("src/renderer/app.js");
const { withoutPaths } = await load("src/renderer/export.js");
const { fileName, makeExportHandler, MAX_EXPORT } = await load("src/main/export.js");
const { SidecarLog } = await load("src/main/sidecar/log.js");
const { fillPalette } = await load("src/shared/palette.js");

const page = fillPalette(readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8"));

/** The screen with the company open, and the files its button hands over. */
async function open(view = madeUpView(), exportCheck = async () => ({ ok: true, data: { saved: true } })) {
  const dom = new JSDOM(page);
  const doc = dom.window.document;
  const sent = [];
  const app = mountApp(doc, madeUpBridge(view, { exportCheck: (name, html) => (sent.push({ name, html }), exportCheck(name, html)) }));
  await app.idle();
  doc.querySelector("#search").value = "x";
  doc.querySelector("#search").dispatchEvent(new dom.window.Event("input"));
  await app.idle();
  doc.querySelector("button.pick").click();
  await app.idle();
  await new Promise((r) => setTimeout(r, 0)); // the report is drawn once its reads are answered
  const button = () => doc.querySelector(".export button");
  return {
    doc, sent, button,
    said: () => doc.querySelector(".export [role=status]"),
    tip(words, { claims = [], who = null } = {}) {
      doc.querySelector("#tip textarea").value = words;
      for (const box of doc.querySelectorAll("#tip .claims input")) box.checked = claims.includes(box.value);
      for (const box of doc.querySelectorAll("#tip .who input")) box.checked = box.value === who;
      doc.querySelector("#tip").dispatchEvent(new dom.window.Event("input"));
    },
    async press() {
      button().click();
      await app.idle();
      await new Promise((r) => setTimeout(r, 0));
      return sent.at(-1)?.html;
    },
  };
}
const read = (html) => new JSDOM(html).window.document;
const words = (node) => node.textContent.replace(/\s+/g, " ").trim();

test("the file holds the eight cards exactly as the screen draws them, chart and gaps included", async () => {
  const screen = await open();
  const file = read(await screen.press());
  const cards = [...file.querySelectorAll("section.card")];
  assert.equal(cards.length, 8);
  const onScreen = [...screen.doc.querySelectorAll("section.card")].map((card) => {
    const copy = card.cloneNode(true);
    copy.querySelectorAll("details").forEach((d) => d.remove()); // History is a control: the file has none
    copy.removeAttribute("data-card");
    return copy.outerHTML;
  });
  assert.deepEqual(cards.map((c) => c.outerHTML), onScreen);
  assert.equal(file.querySelectorAll("svg.bo-chart polyline").length, 1);
  assert.match(file.querySelector("svg.bo-chart").getAttribute("aria-label"), /broke out on/);
  const all = words(file.body);
  assert.match(all, /held back: the made-up check on it failed/);
  assert.match(all, /No balance sheet read: /);
  assert.match(all, /too recent: needs 21 sessions after it, and 6 are in/);
  assert.match(all, /What this has meant before: .*\(10,000 cases, made-up stocks, 2018-2026\)/);
  for (const dd of file.querySelectorAll("dd")) assert.ok(words(dd), "no blank answer");
});

test("it says it is a copy and of which day, not advice, and where every answer and the data came from", async () => {
  const file = read(await (await open()).press());
  const all = words(file.body);
  assert.match(words(file.querySelector(".banner")), /^This is a copy, made on \d+ \w{3} \d{4} at \d\d:\d\d IST, of what TipCheck showed for MADEUP\. It does not change/);
  assert.match(all, /This is not advice\. TipCheck does not say buy or sell/);
  const rows = Object.fromEntries([...file.querySelectorAll(".from dl.facts > div")].map((r) => [words(r.querySelector("dt")), words(r.querySelector("dd"))]));
  assert.equal(rows["1 · Results quality"], "1 answer, version 1.0.0, worked out 1 Jan 2027. Data to 29 Dec 2026.");
  assert.equal(rows["2 · How price took past results"], "3 answers, version 1.0.0, worked out 1 Jan 2027. Data to 29 Dec 2026.");
  assert.equal(rows["3 · Shareholding and pledges"], "Version v4, worked out 14 Dec 2026. Data to 30 Sep 2026.");
  assert.equal(rows["6 · Valuation"], "1 answer, version v4, worked out 14 Dec 2026. Data to 30 Sep 2026.");
  assert.equal(rows["7 · Balance sheet and cash"], "No stored answer.");
  assert.equal(rows["Results filings"], "NSE: 12 filings, 31 Mar 2024 to 30 Sep 2026. Last fetched 14 Dec 2026.");
  assert.match(rows["Daily prices"], /^Upstox: 62 days, 1 Oct 2026 to .* 20:30 IST\.$/);
  assert.equal(rows["NIFTYBEES (the Nifty 50 fund)"], "None held.");
  assert.match(rows["The studies' answers"], /seed made-up/);
  assert.equal(rows["What this has meant before"], "TipCheck's own studies: evidence pack made-up, measured 14 Dec 2026.");
});

test("it stands alone: no script, no outside file, no request, in light, dark and on paper", async () => {
  const html = await (await open()).press();
  assert.ok(html.startsWith("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"));
  const file = read(html);
  assert.equal(file.querySelectorAll("script, link, img, iframe, object, embed, base, form, input, button, a, details, [src], [href], [style]").length, 0);
  for (const node of file.querySelectorAll("*")) for (const { name } of node.attributes) assert.doesNotMatch(name, /^on|^data-/);
  assert.match(file.querySelector("meta[http-equiv]").content, /^default-src 'none'; style-src 'unsafe-inline'$/);
  const css = [...file.querySelectorAll("style")].map((s) => s.textContent).join("\n");
  assert.doesNotMatch(css, /url\(|@import|@font-face/);
  assert.match(css, /@media screen and \(prefers-color-scheme:dark\)/);
  assert.match(css, /@media print/);
  assert.doesNotMatch(html, /https?:|file:/);
});

test("the tip goes in without who gave it, and the button says so", async () => {
  const screen = await open();
  assert.equal(screen.button().textContent, "Export this check (who told you is left out)");
  assert.match(screen.said().textContent, /the words you typed/);
  screen.tip("It will double.", { claims: ["cheap"], who: "Social media" });
  assert.equal(screen.doc.querySelector("section.tip .badge").textContent, "Social media", "the screen still shows it");
  const html = await screen.press();
  const tip = read(html).querySelector("section.tip");
  assert.match(words(tip), /“It will double\.”.*“It is cheap”.*P\/E of 20\.0/);
  assert.doesNotMatch(html, /Social media/);
});

test("hostile names and tip words are text in the file, never markup", async () => {
  const bad = `</title></style><script>alert(1)</script><img src=x onerror=alert(2)>"'&`;
  const view = madeUpView({ name: bad });
  view.company.sector = `<svg onload=alert(3)>`;
  view.aliases = [{ kind: "name", value: `<a href="javascript:alert(4)">x</a>`, valid_from: null, valid_to: null }];
  view.report.vs_market.run.reason = `<iframe src="https://example.com"></iframe>`;
  view.report.results_quality.meant_before.line.statement = `<style>*{display:none}</style>`;
  const screen = await open(view);
  screen.tip(`--><script>alert(5)</script>`);
  const html = await screen.press();
  assert.doesNotMatch(html, /<script|<img|<iframe|<a /i);
  const file = read(html);
  assert.equal(file.querySelectorAll("style").length, 1);
  assert.equal(file.querySelectorAll("svg").length, 1, "the chart alone");
  assert.equal(file.querySelector("header.company h2").textContent, bad);
  assert.ok(file.title.startsWith(bad));
  assert.equal(file.querySelector("section.tip .words").textContent, `“--><script>alert(5)</script>”`);
  assert.equal(file.querySelectorAll("section.card").length, 8);
});

test("a path that a stored reason quotes is taken out, and ordinary words are left", async () => {
  const view = madeUpView();
  view.report.vs_market.run.reason = "FileNotFoundError: [Errno 2] No such file or directory: '/Users/Asha Rao/Library/Application Support/TipCheck/market.sqlite'";
  const screen = await open(view);
  const html = await screen.press();
  assert.doesNotMatch(html, /Asha|Library|market\.sqlite/);
  assert.match(html, /No such file or directory: \(a file on that computer\)/);
  for (const path of ["/home/asha/x.db", "/Users/Asha Rao/x/y.db", "C:\\Users\\Asha Rao\\AppData\\x.db", "D:\\data\\asha.db", "\\\\asha-pc\\share", "file:///home/asha/x", "/var/asha/x", "(/opt/asha/x)", '"/mnt/a b/asha"', "db=/srv/asha/x"]) {
    assert.doesNotMatch(withoutPaths(`could not open ${path}`), /asha/i, path);
  }
  for (const plain of ["P/E of 20.0 and EV/EBITDA", "31/12/2026", "a-made-up-study/answer.md:1", "profit and/or loss", "see https://example.com/a/b", "8 of 10 / so far", "the studies' answer"]) assert.equal(withoutPaths(plain), plain);
});

test("the page says how it ended: saved, cancelled, or not and why", async () => {
  let answer = { ok: true, data: { saved: true } };
  const screen = await open(madeUpView(), async () => answer);
  const before = screen.said().textContent;
  await screen.press();
  assert.match(screen.said().textContent, /^Saved\. The file is a copy/);
  answer = { ok: true, data: { saved: false } };
  await screen.press();
  assert.equal(screen.said().textContent, before, "a cancelled dialog leaves nothing behind");
  answer = { ok: false, error: "export_failed", reason: "the disk is full" };
  await screen.press();
  assert.equal(screen.said().textContent, "The file was not saved: the disk is full. Nothing here has changed; try again, or choose another folder.");
  assert.equal(screen.said().className, "error");
  assert.equal(screen.button().disabled, false);
});

// --- main's end ------------------------------------------------------------------------------------

const HTML = "<!doctype html>\n<html></html>\n";
const now = () => new Date("2026-12-31T20:00:00Z"); // already 1 Jan in India
const write = (path, text) => writeFile(path, text, "utf8");

test("main writes only where the dialog said, and never tells the page where", async () => {
  const dir = tempDir("export");
  const asked = [];
  const save = makeExportHandler({ choose: async (name) => (asked.push(name), join(dir, "mine.html")), write, clean: (t) => t, now });
  assert.deepEqual(await save("M&M", HTML), { ok: true, data: { saved: true } });
  assert.deepEqual(asked, ["TipCheck M&M 2027-01-01.html"]);
  assert.deepEqual(readdirSync(dir), ["mine.html"]);
  assert.equal(readFileSync(join(dir, "mine.html"), "utf8"), HTML);
  assert.equal(fileName("../../etc/<x>\\..", now()), "TipCheck etc x 2027-01-01.html");
  assert.equal(fileName("///", now()), "TipCheck check 2027-01-01.html");
});

test("a cancelled dialog writes nothing, and a second one does not open over the first", async () => {
  let cancel;
  const save = makeExportHandler({ choose: () => new Promise((r) => (cancel = r)), write: () => assert.fail("nothing is written"), clean: (t) => t, now });
  const first = save("X", HTML);
  assert.deepEqual(await save("X", HTML), { ok: false, error: "bad_request", reason: "a save dialog is already open" });
  cancel(null);
  assert.deepEqual(await first, { ok: true, data: { saved: false } });
});

test("a failed write says why in words, with no path in it", async () => {
  const dir = tempDir("export");
  const to = (path) => makeExportHandler({ choose: async () => path, write, clean: (t) => t, now })("X", HTML);
  assert.deepEqual(await to(join(dir, "gone", "x.html")), { ok: false, error: "export_failed", reason: "that folder is not there any more" });
  assert.deepEqual(await to(dir), { ok: false, error: "export_failed", reason: "that name is a folder's" });
  const odd = await makeExportHandler({ choose: async () => "/x", write: async () => { throw new Error("no luck at /home/asha"); }, clean: (t) => t, now })("X", HTML);
  assert.deepEqual(odd, { ok: false, error: "export_failed", reason: "the computer refused" });
});

test("main takes out any token it knows, and refuses what is not an exported check", async () => {
  const dir = tempDir("export");
  const log = new SidecarLog(null);
  log.redact("sidecar-token-1234");
  const file = join(dir, "x.html");
  let asked = 0;
  const save = makeExportHandler({ choose: async () => (asked++, file), write, clean: (t) => log.clean(t), now });
  await save("X", `${HTML}sidecar-token-1234`);
  assert.doesNotMatch(readFileSync(file, "utf8"), /sidecar-token/);
  writeFileSync(file, "kept");
  for (const bad of [["X", null], [1, HTML], ["X", "MZ"], ["X", `${HTML}<script>`], ["X", HTML + " ".repeat(MAX_EXPORT)]]) {
    assert.equal((await save(...bad)).error, "bad_request");
  }
  assert.equal(asked, 1);
  assert.equal(readFileSync(file, "utf8"), "kept");
  assert.ok(existsSync(file));
});
