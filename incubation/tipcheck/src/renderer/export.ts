// "Export a check": what is on the screen for one company, as one HTML file that opens in any browser
// with no network, no script and no other file. The cards in it are the page's own, copied as they
// stand, under the page's own sheet (#look) and the palette, so the file and the screen cannot drift:
// nothing about a card is written here. What is added is what a copy needs away from the app - when it
// was made, where each answer and the data came from, and that it is not advice.
//
// What is left out: who gave the tip, the controls, each card's History, and any path on this computer
// that a stored reason quotes. Everything goes in as text, as on the page. Main writes the file
// (main/export.ts), and this page never learns where.

import type { Answered, Bridge, CardId, Held, HeldSpan, MeantBefore, ReportView, Run } from "../shared/api.js";
import { paletteCss } from "../shared/palette.js";
import { date } from "./format.js";
import { plural } from "./gaps.js";
import { span, when } from "./pull.js";

type El = <K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string) => HTMLElementTagNameMap[K];

/** The report on the screen: what it was drawn from, and the seed the store was built from. */
export interface Shown {
  view: ReportView;
  held: Held | null;
  seed: string | null;
}

export interface ExportHooks {
  el: El;
  track<T>(work: Promise<T>): Promise<T>;
  /** The element the report is drawn in. */
  screen: HTMLElement;
  shown(): Shown | null;
}

export interface Exporter {
  /** The button and how the last export of this company ended; one element, moved into each new drawing. */
  control(companyId: number): HTMLElement;
}

export const BUTTON = "Export this check (who told you is left out)";
const NOTE = "One file, written only where you choose: the report below as it stands, with any claims you ticked and the words you typed.";

export function mountExport(doc: Document, bridge: Bridge, { el, track, screen, shown }: ExportHooks): Exporter {
  const box = el("div", "export");
  const button = el("button", "", BUTTON);
  button.type = "button";
  const said = el("span", "note", NOTE);
  said.setAttribute("role", "status");
  box.append(button, said);
  let company: number | null = null;

  const say = (words: string, failed = false) => {
    said.className = failed ? "error" : "note";
    said.textContent = words;
  };

  async function save(): Promise<void> {
    const now = shown();
    if (!now || button.disabled) return;
    button.disabled = true;
    const asked = now.view.company.company_id;
    try {
      const html = exportHtml(doc, screen, now, new Date());
      const answer = await track(bridge.exportCheck(now.view.company.display_name, html));
      if (company !== asked) return;
      if (!answer.ok) say(`The file was not saved: ${answer.reason ?? answer.error}. Nothing here has changed; try again, or choose another folder.`, true);
      else if (answer.data.saved) say("Saved. The file is a copy of this report as it is now; it will not change when the report does.");
      else say(NOTE);
    } catch {
      if (company === asked) say("The file was not saved: TipCheck could not make it. Nothing here has changed.", true);
    } finally {
      button.disabled = false;
    }
  }
  button.addEventListener("click", () => void save());

  return {
    control(companyId) {
      if (companyId !== company) say(NOTE);
      company = companyId;
      return box;
    },
  };
}

// --- the file ------------------------------------------------------------------------------------

/** What the page's own sheet has no need of: the added sections, and paper. */
const COPY_CSS = `
main { margin: 0 auto; }
p { margin: 0; }
.from { border-top: 1px solid var(--line); padding-top: 10px; display: flex; flex-direction: column; gap: 6px; }
.from h2 { margin: 0; font-size: 16px; }
.from dl.facts div { grid-template-columns: minmax(120px, 24%) 1fr; }
p, dt, dd, h2 { overflow-wrap: anywhere; }
@media print {
  @page { margin: 14mm; }
  html, body { font-size: 12px; }
  main { max-width: none; padding: 0; }
  .cards { display: block; }
  .card, section.tip { break-inside: avoid; margin-bottom: 10px; }
  .from dl.facts div { break-inside: avoid; }
}
`;

const LEFT_OUT = ".said-by, .export, details, button, input, script, style, link, img, iframe";

export function exportHtml(doc: Document, screen: HTMLElement, { view, held, seed }: Shown, now: Date): string {
  const look = doc.getElementById("look")?.textContent;
  if (!look) throw new Error("the page has no sheet to copy");
  const name = view.company.display_name;
  const out = doc.implementation.createHTMLDocument(`${name} · TipCheck, a copy made on ${istDay(now)}`);
  const el: El = (tag, cls, text) => {
    const node = out.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const meta = (attrs: Record<string, string>) => {
    const node = out.createElement("meta");
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  };
  out.documentElement.lang = "en";
  out.head.prepend(
    meta({ charset: "utf-8" }),
    meta({ "http-equiv": "Content-Security-Policy", content: "default-src 'none'; style-src 'unsafe-inline'" }),
    meta({ name: "viewport", content: "width=device-width, initial-scale=1" }),
  );
  out.head.append(el("style", "", `${paletteCss()}\n${look.replace(/\/\*[\s\S]*?\*\//g, "")}\n${COPY_CSS}`));

  const main = el("main");
  const top = el("div", "top");
  top.append(el("h1", "", "TipCheck"));
  main.append(
    top,
    el("p", "banner", `This is a copy, made on ${istDay(now)} at ${ist(now).slice(11, 16)} IST, of what TipCheck showed for ${name}. It does not change: results, prices and runs after that are not in it. Where it says “this computer”, it means the one it was made on.`),
    el("p", "", "This is not advice. TipCheck does not say buy or sell, and the report adds up to no score."),
  );
  for (const part of [...screen.children]) {
    const copy = out.importNode(part, true);
    copy.querySelectorAll(LEFT_OUT).forEach((node) => node.remove());
    for (const node of [copy, ...copy.querySelectorAll("*")]) {
      for (const attr of [...node.attributes]) if (attr.name.startsWith("data-")) node.removeAttribute(attr.name);
    }
    main.append(copy);
  }
  main.append(
    section(el, "Where each answer comes from", view.cards.map((card, i) => [
      `${i + 1} · ${screen.querySelector(`section.card[data-card="${card}"] h3`)?.textContent?.replace(/^\d+ · /, "") ?? card}`,
      answerFrom(view, card),
    ])),
    section(el, "Where the data came from", dataFrom(view, held, seed)),
  );
  out.body.append(main);

  const walk = out.createTreeWalker(main, 4 /* NodeFilter.SHOW_TEXT */);
  for (let node = walk.nextNode(); node; node = walk.nextNode()) node.nodeValue = withoutPaths(node.nodeValue ?? "");
  return `<!doctype html>\n${out.documentElement.outerHTML}\n`;
}

function section(el: El, title: string, rows: [string, string][]): HTMLElement {
  const box = el("section", "from");
  const dl = el("dl", "facts");
  for (const [label, words] of rows) {
    const row = el("div");
    row.append(el("dt", "", label), el("dd", "", words));
    dl.append(row);
  }
  box.append(el("h2", "", title), dl);
  return box;
}

const ist = (now: Date) => new Date(now.getTime() + 5.5 * 3_600_000).toISOString();
const istDay = (now: Date) => date(ist(now));

/** Every stored answer a card was drawn from, wherever in the card it stands. */
function answersIn(value: unknown, found = new Map<number, Answered["result"]>()): Map<number, Answered["result"]> {
  if (Array.isArray(value)) value.forEach((v) => answersIn(v, found));
  else if (value && typeof value === "object") {
    const result = (value as Partial<Answered>).result;
    if (result && typeof result === "object" && "computed_at" in result) found.set(result.result_id, result);
    else Object.values(value).forEach((v) => answersIn(v, found));
  }
  return found;
}

/** "23 answers, version v4, worked out 14 Dec 2026. Data to 30 Sep 2026." */
function answerFrom(view: ReportView, card: CardId): string {
  const { run } = view.report[card] as { run: Run | null };
  const groups = new Map<string, number>();
  for (const { version, computed_at } of answersIn(view.report[card]).values()) {
    const key = `version ${version}, worked out ${date(computed_at)}`;
    groups.set(key, (groups.get(key) ?? 0) + 1);
  }
  const made = [...groups].map(([how, count]) => `${plural(count, "answer")}, ${how}`);
  if (!made.length && run) made.push(`Version ${run.version}, worked out ${date(run.finished_at ?? run.started_at)}`);
  if (!made.length) return "No stored answer.";
  return `${made.join("; ")}. ${run?.data_as_of ? `Data to ${date(run.data_as_of)}.` : "The date its data ends was not recorded."}`;
}

function dataFrom(view: ReportView, held: Held | null, seed: string | null): [string, string][] {
  const packs = new Set(Object.values(view.report).flatMap((card) => {
    const pack = (card as { meant_before?: MeantBefore } | null)?.meant_before?.pack;
    return pack?.version ? [`${pack.version}${pack.dated ? `, measured ${date(pack.dated)}` : ""}`] : [];
  }));
  const studies: [string, string][] = [
    ["The studies' answers", seed ? `TipCheck's own studies, as they came with the app (seed ${seed}).` : "TipCheck's own studies, as they came with the app; which seed is not known."],
    ["What this has meant before", packs.size ? `TipCheck's own studies: evidence pack ${[...packs].join("; ")}.` : "No evidence pack recorded."],
  ];
  if (!held) return [...studies, ["Filings and prices", "What was held for this company could not be read when the copy was made."]];
  const kept = (s: HeldSpan | undefined, one: string, from: string) =>
    s?.count ? `${from}: ${plural(s.count, one)}, ${span(s)}. Last fetched ${when(s.fetched_at)}.` : "None held.";
  return [
    ["Results filings", kept(held.results, "filing", "NSE")],
    ["Shareholding filings", kept(held.shareholding, "filing", "NSE")],
    ["Splits and bonuses", kept(held.corporate_actions, "item", "NSE")],
    ["Announcements and news", kept(held.news, "item", "NSE")],
    ["Daily prices", kept(held.prices, "day", "Upstox")],
    ...held.pulls.map(({ route, name }): [string, string] => [name, kept(held.benchmarks[route], "day", "Upstox")]),
    ["The average and the median stock", "Worked out from NSE's whole-market daily files, where a card shows them; where they are not here, the card says so."],
    ...studies,
  ];
}

const PATHS = [
  // Quoted, as an error names a file: the whole of it, spaces too.
  /(["'])(?:file:\/\/)?(?:\/|[A-Za-z]:[\\/]|\\\\)[^"'\n]*?[\\/][^"'\n]*\1/g,
  // A home folder, whose name can hold a space.
  /(?:file:\/\/|(?<!\w))\/(?:home|Users)\/[^/\n]{1,64}(?:\/\S*)?/g,
  /[A-Za-z]:[\\/]Users[\\/][^\\/\n]+(?:[\\/]\S*)?/gi,
  // Any other: from the root, two names deep or more.
  /(?:file:\/\/|(?<![\w/.]))\/[^\s/"'<>]+\/[^\s"'<>]*/g,
  /(?<!\w)(?:[A-Za-z]:\\|\\\\)[^\s"'<>]+/g,
];

/** `text` with any path on a computer replaced: a run's stored reason can quote an error that names a file. */
export const withoutPaths = (text: string): string => PATHS.reduce((words, path) => words.replace(path, "(a file on that computer)"), text);
