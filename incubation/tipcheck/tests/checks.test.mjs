// "Run the checks", the tip and the card anatomy, end to end without Electron: the renderer mounted in
// jsdom on index.html, its bridge answered by main's handlers through the real SidecarManager and the
// real Python sidecar over a store built from the committed seed pack. The sidecar runs from the
// test-only entry, whose process refuses any address but loopback and whose checks ask a stand-in for
// nsefilings that serves the step-5 fixture filings - so a run fetches, reads and writes for real,
// and no request leaves this computer.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { JSDOM } from "jsdom";
import { load, PYTHON, REPO, ROOT, tempDir, waitFor, withFakeUpstox } from "./helpers.mjs";

const { SidecarManager } = await load("src/main/sidecar/manager.js");
const { SidecarLog } = await load("src/main/sidecar/log.js");
const { resolveLaunch, sidecarEnv, latestSeedPack } = await load("src/main/sidecar/launch.js");
const { makeHandlers } = await load("src/main/bridge.js");
const { appPaths } = await load("src/main/paths.js");
const { mountApp, meantWords, cardFinding } = await load("src/renderer/app.js");

const userData = tempDir("checks");
const paths = appPaths({ userData, packaged: false, resourcesPath: "/nowhere", appPath: ROOT });
const listeners = [];
const SIGNED_OUT = { keys: "none", keychainProblem: null, redirectUri: "", phase: "signed_out", account: null, expiresAt: null, endedAt: null, error: null };
let manager;
let dom;
let app;
let handlers;

before(async () => {
  manager = new SidecarManager({
    fetch,
    log: new SidecarLog(paths.log),
    onChange: (s) => listeners.forEach((fn) => fn(s)),
    spawnSpec: (token) => {
      const launch = resolveLaunch(
        { packaged: false, resourcesPath: "/nowhere", repoRoot: paths.repoRoot, platform: process.platform, env: { TIPCHECK_PYTHON: PYTHON }, exists: existsSync },
        { db: paths.db, seed: latestSeedPack(paths.seedRoot, readdirSync) },
      );
      return { command: launch.command, args: withFakeUpstox(launch).args, cwd: launch.cwd, env: { ...sidecarEnv(process.env, token), FAKE_UPSTOX_DIR: userData } };
    },
  });
  handlers = makeHandlers(manager);
  const bridge = {
    state: async () => handlers.state(),
    onState: (fn) => listeners.push(fn),
    findCompanies: (text) => handlers.findCompanies(text),
    report: (id) => handlers.report(id),
    history: (id, check) => handlers.history(id, check),
    held: (id) => handlers.held(id),
    checks: (id) => handlers.checks(id),
    runChecks: (id) => handlers.runChecks(id),
    pullPrices: async () => {
      throw new Error("nothing is pulled here");
    },
    upstox: { state: async () => SIGNED_OUT, onState: () => {} },
    restartSidecar: () => handlers.restart(),
    logs: async () => [],
  };
  dom = new JSDOM(readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8"));
  dom.window.fetch = () => {
    throw new Error("the renderer must not fetch");
  };
  app = mountApp(dom.window.document, bridge);
  void manager.start();
  await waitFor(() => manager.state().store?.state === "ready", 240_000, "the store");
  await app.idle();
});

after(async () => {
  await manager?.stop();
});

const doc = () => dom.window.document;
const $ = (sel) => doc().querySelector(sel);
const $$ = (sel) => [...doc().querySelectorAll(sel)];
const card = (id) => $(`section.card[data-card="${id}"]`);
const row = (id) => $(`#checks .stp[data-check="${id}"]`);

async function pick(text, name) {
  const input = $("#search");
  input.value = text;
  input.dispatchEvent(new dom.window.Event("input"));
  await waitFor(() => $$("button.pick").length > 0, 10_000, `results for ${text}`);
  await app.idle();
  $$("button.pick").find((b) => b.querySelector(".sym").textContent === name).click();
  await waitFor(() => $("header.company h2")?.textContent === name, 10_000, `${name}'s report`);
  await app.idle();
}

test("every card has a finding, its facts, what it has meant before with its sample size, and a count", async () => {
  await pick("NAZARA", "NAZARA");
  const rq = card("results_quality");
  assert.equal(rq.querySelector("p.finding").textContent, "Jul–Sep 2026: profit up 204.2% on a year earlier, weaker underneath: tax rate lower.");
  const meant = rq.querySelector("p.meant").textContent;
  assert.match(meant, /^What this has meant before: With one sign against the headline, price followed a profit-up quarter 32% of the time and opposed it 29%\. \(712 cases, 550 stocks, 2018-2026\)\./);
  assert.match(meant, /Against: With no sign against the headline, .* \(1,247 cases, 550 stocks, 2018-2026\)\./);
  assert.match(meant, /From the evidence pack dec-2026, measured 14 Dec 2026: results-reaction-18-v4\/answer\.md:32\.$/);
  assert.equal(rq.querySelector(".count").textContent, "8 quarters");
  for (const section of $$("section.card")) {
    assert.ok(section.querySelector("p.finding")?.textContent, `${section.dataset.card} has a finding`);
    assert.ok(section.querySelector("dl.facts"), `${section.dataset.card} has its facts`);
    assert.match(section.querySelector("p.meant").textContent, /^What this has meant before: /);
    assert.ok(section.querySelector(".count")?.textContent, `${section.dataset.card} has a count`);
  }
  assert.match(card("price_reaction").querySelector("p.meant").textContent, /\(3,152 cases, 550 stocks, 2018-2026\)/);
  assert.equal(card("price_reaction").querySelector("p.finding").textContent, "Of 8 results judged, the price followed 1, ignored 5 and went against 2.");
  // The balance sheet's line is the one for its finding, borrowings over equity.
  assert.equal(card("balance_sheet").querySelector("p.finding").textContent, "Borrowings are 0.02 times equity.");
  assert.match(card("balance_sheet").querySelector("p.meant").textContent, /^What this has meant before: Borrowings over equity did not separate: 32% to 36% across the buckets\. \(3,152 cases, 550 stocks, 2018-2026\)\./);
  // There is no overall verdict anywhere: "overall" is only ever said to say there is none.
  const page = $("main").textContent;
  for (const said of page.matchAll(/(\S+) overall/gi)) assert.equal(said[1].toLowerCase(), "no", `"${said[0]}" is not a verdict`);
  assert.doesNotMatch(page, /\bgrade\b|traffic light|verdict:|\d+ of 8 checks/i);
});

test("a quarter the studies measured no line for says why, instead of borrowing one", () => {
  const shown = meantWords({ line: null, against: null, none_because: "the studies measured the signs underneath only on quarters whose profit rose; this one fell", pack: { version: "dec-2026", dated: "2026-12-14" } });
  assert.deepEqual(shown, { text: "no line from the studies applies: the studies measured the signs underneath only on quarters whose profit rose; this one fell.", missing: true });
});

test("the tip is optional, and once given is answered at the top of the report", async () => {
  await pick("NAZARA", "NAZARA");
  await waitFor(() => $$("#checks .stp").length === 8, 10_000, "the checks");
  assert.equal($("section.tip"), null, "no tip, no tip block");
  const claim = $$("#tip .claims input").find((b) => b.value === "results_strong");
  claim.checked = true;
  $$("#tip .claims input").find((b) => b.value === "cheap").checked = true;
  $$("#tip .who input").find((b) => b.value === "Broker").checked = true;
  $("#tip textarea").value = "Profit is up 13 times. Buy for a quarter.";
  $("#tip").dispatchEvent(new dom.window.Event("input"));
  const tip = $("section.tip");
  assert.ok(tip, "the tip is answered");
  assert.equal(tip.previousElementSibling.tagName, "HEADER", "at the top of the report, before the cards");
  assert.equal(tip.querySelector(".badge").textContent, "Broker");
  assert.equal(tip.querySelector(".words").textContent, "“Profit is up 13 times. Buy for a quarter.”");
  const answered = Object.fromEntries([...tip.querySelectorAll("dl.facts > div")].map((r) => [r.dataset.claim, r.querySelector("dd").textContent]));
  assert.match(answered.results_strong, /^Results quality \(card 1\): Jul–Sep 2026: profit up 204\.2% on a year earlier, weaker underneath: tax rate lower\. — the stored answer, not run in the app yet$/);
  assert.match(answered.cheap, /^Valuation \(card 6\): P\/E of 1,175\.6 at the latest release\. — the stored answer, not run in the app yet$/);
  // It stays while another company is read, and leaves when every part of it is cleared.
  await pick("PVR", "PVRINOX");
  assert.ok($("section.tip"));
  for (const box of $$("#tip input")) box.checked = false;
  $("#tip textarea").value = "";
  $("#tip").dispatchEvent(new dom.window.Event("input"));
  assert.equal($("section.tip"), null);
});

test("a claim whose card has nothing stored says so, rather than calling it the stored answer", async () => {
  await pick("ACC", "ACC");
  await waitFor(() => $$("#checks .stp").length === 8, 10_000, "the checks");
  for (const code of ["results_strong", "cheap"]) $$("#tip .claims input").find((b) => b.value === code).checked = true;
  $("#tip").dispatchEvent(new dom.window.Event("input"));
  const answered = Object.fromEntries([...$$("section.tip dl.facts > div")].map((r) => [r.dataset.claim, r.querySelector("dd").textContent]));
  assert.match(answered.results_strong, /^Results quality \(card 1\): .* — nothing stored; not run in the app yet$/);
  assert.match(answered.cheap, /^Valuation \(card 6\): .* — nothing stored; not run in the app yet$/);
  for (const box of $$("#tip input")) box.checked = false;
  $("#tip").dispatchEvent(new dom.window.Event("input"));
  assert.equal($("section.tip"), null);
});

test("Run the checks lists the eight in order, runs results quality, shareholding, the balance sheet and risks and news live, and their cards then show the app's runs", async () => {
  await pick("NAZARA", "NAZARA");
  await waitFor(() => $$("#checks .stp").length === 8, 10_000, "the checks");
  assert.deepEqual($$("#checks .stp").map((r) => r.dataset.check), ["results_quality", "price_reaction", "shareholding", "breakouts", "vs_market", "valuation", "balance_sheet", "risks_news"]);
  assert.match(row("results_quality").textContent, /The app runs this check/);
  assert.match(row("shareholding").textContent, /The app runs this check/);
  assert.match(row("balance_sheet").textContent, /The app runs this check/);
  assert.match(row("price_reaction").textContent, /it reads the day prices held on this computer, and fetches nothing\./);
  assert.doesNotMatch(row("price_reaction").textContent, /fetches what is missing from NSE/);
  assert.match(row("valuation").textContent, /The app runs this check: it fetches what is missing from NSE's archive, reads the filings since 2018, and prices them on the day prices held on this computer; it fetches no prices\./);
  const button = [...$$("#checks button")].find((b) => /Run the checks/.test(b.textContent));
  assert.equal(button.disabled, false);
  button.click();
  await waitFor(async () => {
    await app.idle();
    return ["results_quality", "shareholding", "balance_sheet"].every((c) => /partial/.test(row(c).querySelector(".s").textContent))
      && /done/.test(row("risks_news").querySelector(".s").textContent);
  }, 120_000, "the run to end");
  await app.idle();
  const said = row("results_quality").textContent;
  assert.match(said, /1 of 23 quarters since 2018 read\. 22 were not\./);
  assert.match(said, /Why: 22 of 23 releases not answered: 18 the fetch failed: not among the fixtures; 4 an earlier filing is unavailable: the fetch failed: not among the fixtures/);
  assert.doesNotMatch(said, /https:/, "one count per cause, not one line per file");
  assert.match(said, /5 of 23 filings fetched from NSE\. 18 could not be fetched this time; the next run asks again\./);
  assert.match(said, /Wrote run \d+: added 0, overwrote 0, kept 1 earlier answer in the history\./);
  assert.ok(row("results_quality").classList.contains("amber"), "a partial run is drawn amber, with why");
  assert.match(card("results_quality").querySelector("p.run").textContent, /^partial .* · run in the app, 1\.0\.0 · data to 30 Sep 2026 · added 0, overwrote 0, kept 1 · 22 of 23 releases not answered/);
  // The balance sheet read the files results quality fetched, and asked NSE for nothing itself.
  const balance = row("balance_sheet").textContent;
  assert.match(balance, /5 of 23 releases since 2018 read\. 18 were not\. 18 filings are not on this computer: this run asked NSE for them once already, and does not ask twice\./);
  assert.match(balance, /Wrote run \d+: added 1, overwrote 0, kept 4 earlier answers in the history\./);
  assert.match(card("balance_sheet").querySelector("p.run").textContent, /^partial .* · run in the app, 1\.0\.0 · data to 30 Sep 2026 · added 1, overwrote 0, kept 4 · 18 of 23 releases not answered/);
  const shp = row("shareholding").textContent;
  assert.match(shp, /4 of 23 quarter ends since 2018 read\. 19 were not\./);
  assert.match(card("shareholding").querySelector("p.run").textContent, /^partial .* · run in the app, 1\.0\.0 · /);
  // With no prices held the valuation cannot run, asks NSE for nothing, and the studies' answers stay.
  assert.match(row("valuation").textContent, /No day prices are held for this company\. Sign in to Upstox, pull its prices, and run this again\./);
  assert.match(card("valuation").querySelector("p.run").textContent, /^could not run .* · run in the app, 1\.0\.0 · .*no day prices are held for this company/);
  assert.equal(card("valuation").querySelector("p.finding").textContent, "P/E of 1,175.6 at the latest release.");
  // Risks and news ran after it: the pledge from the store, the surveillance file and the feed from NSE's archive.
  assert.match(row("risks_news").textContent, /Pledged: 87\.7% of the promoters' shares \(30 Sep 2026 filing\)\. Surveillance: no stage in NSE's file of 29 Dec 2026\./);
  const risks = card("risks_news");
  assert.equal(risks.querySelector("p.finding").textContent, "Bad news before the Jul–Sep 2026 results: management exit: CEO/MD/CFO; management exit: other director/KMP.");
  const facts = Object.fromEntries([...risks.querySelectorAll("dl.facts > div")].map((r) => [r.querySelector("dt").textContent, r.querySelector("dd").textContent]));
  assert.equal(facts["Pledged, of the promoters' shares"], "87.7% (30 Sep 2026)");
  assert.equal(facts["NSE surveillance"], "none (29 Dec 2026)");
  assert.match(risks.querySelector("p.meant").textContent, /a bad item in the window went with price following 36% .* \(47 cases, 550 stocks, Sep-2026 quarter\)/);
  // Its one release since 22 Sep 2026 holds a bad item, so nothing is left unread: done.
  assert.match(risks.querySelector("p.run").textContent, /^done .* · run in the app, 1\.0\.0/);
  const asked = readFileSync(join(userData, "nse-asked.txt"), "utf8").trim().split("\n");
  const xbrl = asked.filter((url) => url.startsWith("https://nsearchives.nseindia.in/corporate/xbrl/"));
  assert.equal(new Set(xbrl).size, 23 + 38, "each of NAZARA's listed files was asked for once: 23 results, 38 shareholding");
  assert.equal(xbrl.length, 23 + 38);
  // NSE's public archive only, never its /api/: the filings, then risks and news' three files.
  assert.deepEqual(asked.slice(23 + 38), [
    "https://nsearchives.nseindia.com/content/cm/REG1_IND291226.csv",
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
  ]);
  assert.ok(existsSync(join(userData, "raw", "nse", "results-xbrl", "NAZARA")), "fetched files land in the data folder");
  assert.ok(existsSync(join(userData, "raw", "nse", "shp-xbrl", "NAZARA")));
});

test("with no prices held, breakouts and base keeps the studies' answers and says why", async () => {
  await pick("NAZARA", "NAZARA");
  // The run above had no prices to read: the studies' answers stay, and the run line says why.
  assert.equal(card("breakouts").querySelector("p.finding").textContent, "16 breakouts out of a base, 6 held.");
  assert.match(card("breakouts").querySelector("p.run").textContent, /^could not run .* · no day prices are held for this company/);
  assert.equal(card("breakouts").querySelector("svg"), null, "nothing to draw yet");
});

test("against the market reads the prices held, and shows the average and the median stock with their counts", async () => {
  await pick("NAZARA", "NAZARA");
  const five = () => card("vs_market");
  const facts = () => Object.fromEntries([...five().querySelectorAll("dl.facts > div")].map((r) => [r.querySelector("dt").textContent, r.querySelector("dd").textContent]));
  // The run above had no prices to read: the studies' answers stay, and the run line says why.
  assert.match(five().querySelector("p.run").textContent, /^could not run .* · no day prices are held for this company/);
  assert.equal(facts()["Beat NIFTYBEES (the Nifty 50 fund), a month after results"], "3 of 6");
  assert.equal(facts()["The average stock"], "not measured by the studies");
  execFileSync(PYTHON, [join(ROOT, "tests", "fixtures", "made_up_market.py"), paths.db, $("header.company").dataset.companyId]);
  [...$$("#checks button")].find((b) => /Run the checks/.test(b.textContent)).click();
  await waitFor(async () => {
    await app.idle();
    // The valuation (card 6) runs after this one; the run before could not, so partial is this run's.
    return /^done/.test(row("vs_market").querySelector(".s").textContent) && /^partial/.test(row("valuation").querySelector(".s").textContent);
  }, 120_000, "the run to end");
  await app.idle();
  assert.match(row("vs_market").textContent, /\d+ of \d+ results since 2018 followed for a month and \d+ for three, in the prices held to 2026-12-29\./);
  const shown = facts();
  assert.match(shown["The stock"], /^\+4\.3% in a month/);
  assert.match(shown["NIFTYBEES (the Nifty 50 fund)"], /^\+1\.1% in a month \(the stock \+3\.2 pts\)/);
  assert.match(shown["Its sector, Nifty Media"], /^\+2\.1% in a month \(the stock \+2\.2 pts\)/);
  assert.match(shown["The average stock"], /^[+−]\d+\.\d% in a month \(the stock [+−]\d+\.\d pts\)/);
  assert.match(shown["The median stock"], /^[+−]\d+\.\d% in a month \(the stock [+−]\d+\.\d pts\)/);
  assert.match(five().querySelector("p.rule").textContent, /^Average of 2 stocks\. 1 left out: a price jump NSE's lists do not explain\. 1 left out: under ₹1 on the buying day\./);
  assert.match(five().querySelector("p.finding").textContent, /^Beat NIFTYBEES \(the Nifty 50 fund\) a month after its results (\d+) of \1 times, its sector \1 of \1 and the average stock \d+ of \d+\.$/);
  assert.match(five().querySelector("p.meant").textContent, /\(523 cases, 550 stocks, 2018-2026\)/);
  // The valuation prices the releases whose filings are here on those prices, on the shareholding filing's count.
  assert.match(row("valuation").textContent, /2 of 23 releases since 2018 valued\. 21 were not\./);
  assert.match(card("valuation").querySelector("p.run").textContent, /^partial .* · run in the app, 1\.0\.0 · /);
  assert.match(card("valuation").querySelector("p.meant").textContent, /^What this has meant before: Trailing P\/E did not separate: .* \(3,152 cases, 550 stocks, 2018-2026\)\./);
  assert.match($("header.company").textContent, /only how price took past results \(card 2\), breakouts and base \(card 4\), against the market \(card 5\) and the valuation \(card 6\) were computed from them/);
});

test("how price took past results reads the same prices: the move beside all four, and the line that fits the finding", () => {
  const two = card("price_reaction");
  const shown = Object.fromEntries([...two.querySelectorAll("dl.facts > div")].map((r) => [r.querySelector("dt").textContent, r.querySelector("dd").textContent]));
  assert.match(row("price_reaction").textContent, /\d+ of \d+ results since 2018 have a next session in the prices held to 2026-12-29, and \d+ of those are judged\./);
  assert.match(two.querySelector("p.run").textContent, /^done .* · run in the app, 1\.0\.0/);
  assert.match(two.querySelector("p.finding").textContent, /^Of \d+ results judged, the price followed 0, ignored \d+ and went against 0\.$/); // made-up prices that rise 0.2% a day
  assert.match(shown["The stock"], /^\+0\.2% on \d+ \w+ 2026: barely moved$/);
  assert.match(shown["NIFTYBEES (the Nifty 50 fund)"], /^\+0\.0% \(the stock \+0\.2 pts\)$/);
  assert.match(shown["Its sector, Nifty Media"], /^\+0\.1% \(the stock \+0\.1 pts\)$/);
  for (const name of ["The average stock", "The median stock"]) assert.match(shown[name], /^[+−]?\d+\.\d% \(the stock [+−]?\d+\.\d pts\)$/);
  assert.match(two.querySelector("p.rule").textContent, /Counted: every priced release with a read, the breakout's own included\./);
  assert.match(two.querySelector("p.meant").textContent, /Across 3,152 judged releases, .* \(3,152 cases, 550 stocks, 2018-2026\)/); // its sector barely moved
});

test("breakouts and base reads the prices held, draws them, and says the no-edge finding beside where it stands", async () => {
  await pick("NAZARA", "NAZARA");
  const four = () => card("breakouts");
  // Made-up prices, put in the store as a pull leaves them: 40 sessions in a base, then a breakout.
  execFileSync(PYTHON, ["-c", `
import sys
sys.path[:0] = ["libraries/tipcheckstore/src", "libraries/upstoxday/src"]
from datetime import date, timedelta
from tipcheckstore import connect
from upstoxday.instruments import company_instrument
conn = connect(sys.argv[1]); day = date(2026, 12, 29); closes = [105.0, 104.0, 103.0] + [97.0, 99.0, 96.0, 98.0] * 10
with conn:
    sid = conn.execute("INSERT INTO price_series (instrument_key, vendor, adjustment, fetched_at) VALUES (?, 'upstox', 'vendor_adjusted', '2026-12-29T20:30:00+05:30')", (company_instrument(conn, int(sys.argv[2])),)).lastrowid
    conn.execute("UPDATE price_series SET superseded_by = ? WHERE instrument_key = (SELECT instrument_key FROM price_series WHERE series_id = ?) AND series_id <> ?", (sid, sid, sid))
    for c in closes:
        while day.weekday() > 4: day -= timedelta(days=1)
        conn.execute("INSERT INTO price_bar VALUES (?,?,?,?,?,?,?)", (sid, day.isoformat(), c, c + .5, c - .5, c, 2e6)); day -= timedelta(days=1)
`, paths.db, $("header.company").dataset.companyId], { cwd: REPO });
  [...$$("#checks button")].find((b) => /Run the checks/.test(b.textContent)).click();
  await waitFor(async () => {
    await app.idle();
    return /1 breakout since 2018/.test(row("breakouts").textContent); // the run above ended done too, and found none
  }, 120_000, "the run to end");
  await app.idle();
  assert.equal(four().querySelector("p.finding").textContent, "Broke out of a base on 25 Dec 2026, past ₹99.50, and not closed back at or under the old top in the 2 sessions since. It is watched for 20.");
  const chart = four().querySelector("svg.bo-chart");
  assert.match(chart.getAttribute("aria-label"), /top ₹99\.50 and bottom ₹95\.50; broke out on 25 Dec 2026\.$/);
  assert.match(four().querySelector("p.meant").textContent, /Only 26% of breakouts held: .* \(10,750 cases, NSE, 2014-2025\)/);
  assert.match(four().querySelector("p.edge").textContent, /^No edge found in buying one: .*-0\.06% before costs.*\(10,750 cases, NSE, 2014-2025\)\.$/);
  assert.match($("header.company").textContent, /breakouts and base \(card 4\).*computed from them/);
  assert.doesNotMatch(four().textContent, /\b(buy now|signal|target|bullish|strong)\b/i);
});

test("a second start while one runs is turned away in words", async () => {
  const id = Number($("header.company").dataset.companyId);
  const [first, second] = await Promise.all([handlers.runChecks(id), handlers.runChecks(id)]);
  assert.ok(first.ok !== second.ok, "one starts, the other is refused");
  const refused = first.ok ? second : first;
  assert.equal(refused.error, "checks_running");
  await waitFor(async () => {
    const answer = await handlers.checks(id);
    return answer.ok && !answer.data.progress.running;
  }, 120_000, "the run to end");
  assert.deepEqual(await handlers.runChecks(0), { ok: false, error: "bad_request", reason: "not a company id" });
});

test("card 8 leads with a bad item, then a pledge of 10% or more, then a surveillance stage, then a smaller pledge", () => {
  const ok = (m) => ({ value: null, text: null, status: "ok", reason: null, ...m });
  const finding = ({ pledged, stage, window, newest = "2026-09-30" }) => cardFinding({
    risks_news: {
      flags: window ? [{ result: { subject: "release/2026-09-30/C", subject_date: "2026-09-30", code: window, status: "ok", reason: null }, measures: { categories: ok({ text: "management exit: CEO/MD/CFO" }) } }] : [],
      risks: { result: { subject: "company", code: null, status: "ok", reason: null }, measures: { encumbered_pct_of_promoter: ok({ value: pledged }), surveillance: ok({ text: stage }) } },
      newest_release: { subject: `release/${newest}/C`, period_end: newest },
    },
  }, "risks_news");
  assert.equal(finding({ pledged: 30, stage: "GSM stage 1", window: "flagged" }).text, "Bad news before the Jul–Sep 2026 results: management exit: CEO/MD/CFO.");
  assert.match(finding({ pledged: 11.1, stage: "long-term ASM stage 2", window: "nothing flagged" }).text, /^Promoters have pledged 11\.1% of their shares\.$/);
  assert.equal(finding({ pledged: 5, stage: "long-term ASM stage 2", window: "nothing flagged" }).text, "On NSE's surveillance list: long-term ASM stage 2.");
  assert.match(finding({ pledged: 5, stage: "none", window: "nothing flagged" }).text, /^Promoters have pledged 5\.0% of their shares\.$/);
  assert.equal(finding({ pledged: 0, stage: "none", window: "nothing flagged" }).text, "No promoter shares pledged; no surveillance stage; nothing flagged before the Jul–Sep 2026 results.");
  // A newer release whose window is not answered: the older window is named by its quarter, never as the latest.
  const stale = finding({ pledged: 0, stage: "none", window: "flagged", newest: "2026-12-31" });
  assert.equal(stale.text, "No promoter shares pledged; no surveillance stage. News before the Oct–Dec 2026 results is not available. Bad news before the Jul–Sep 2026 results: management exit: CEO/MD/CFO.");
  assert.equal(stale.missing, true);
  assert.equal(finding({ pledged: 0, stage: "none", window: "nothing flagged", newest: "2026-12-31" }).text, "No promoter shares pledged; no surveillance stage. News before the Oct–Dec 2026 results is not available. Nothing flagged before the Jul–Sep 2026 results.");
});

test("card 8 never reads all clear over a part it did not read: it names each one", () => {
  const ok = (m) => ({ value: null, text: null, status: "ok", reason: null, ...m });
  const unknown = { value: null, text: null, status: "unavailable", reason: "NSE refused the file" };
  const window = (status, code, reason = null) => ({ result: { subject: "release/2026-09-30/C", subject_date: "2026-09-30", code, status, reason }, measures: {} });
  const finding = ({ pledged = unknown, stage = unknown, flags = [], risks = true }) => cardFinding({
    risks_news: {
      flags,
      risks: risks ? { result: { subject: "company", code: null, status: "ok", reason: null }, measures: { encumbered_pct_of_promoter: pledged, surveillance: stage } } : null,
      newest_release: { subject: "release/2026-09-30/C", period_end: "2026-09-30" },
    },
  }, "risks_news");
  // The surveillance file was not read: no pledge and nothing flagged is not all clear.
  const noStage = finding({ pledged: ok({ value: 0 }), flags: [window("ok", "nothing flagged")] });
  assert.equal(noStage.text, "No promoter shares pledged; nothing flagged before the Jul–Sep 2026 results. Not read: NSE's surveillance list.");
  assert.equal(noStage.missing, true);
  // The newest release's window was not read: the news is said to be missing, not left out.
  const noNews = finding({ pledged: ok({ value: 0 }), stage: ok({ text: "none" }), flags: [window("unavailable", null, "no news archive before 22 Sep 2026")] });
  assert.equal(noNews.text, "No promoter shares pledged; no surveillance stage. News before the Jul–Sep 2026 results is not available: no news archive before 22 Sep 2026.");
  assert.equal(noNews.missing, true);
  // Nothing read at all: each part is named.
  assert.equal(finding({ risks: false }).text, "Not read: promoter pledges; NSE's surveillance list. News before the Jul–Sep 2026 results is not available.");
  // A pledge leads, and the unread surveillance list is still named.
  assert.equal(finding({ pledged: ok({ value: 30 }), flags: [window("ok", "nothing flagged")] }).text, "Promoters have pledged 30.0% of their shares. Not read: NSE's surveillance list.");
  // Every part read and clear: the only all-clear line, and not marked missing.
  const clear = finding({ pledged: ok({ value: 0 }), stage: ok({ text: "none" }), flags: [window("ok", "nothing flagged")] });
  assert.equal(clear.text, "No promoter shares pledged; no surveillance stage; nothing flagged before the Jul–Sep 2026 results.");
  assert.equal(clear.missing, false);
});
