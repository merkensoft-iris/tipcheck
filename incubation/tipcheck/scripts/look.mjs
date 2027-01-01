// `npm run look [folder]`: the screen and an exported check, on a made-up company, each in light and in
// dark whatever this computer is set to, side by side on one page to open in a browser. No Electron, no
// sidecar, no store and no request: everything in it is from tests/fixtures/made-up-report.mjs.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";
import { madeUpBridge, madeUpView } from "../tests/fixtures/made-up-report.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const load = (rel) => import(join(root, "out", "test", rel));
const { mountApp } = await load("src/renderer/app.js");
const { mountSignIn } = await load("src/renderer/signin.js");
const { fillPalette } = await load("src/shared/palette.js");

const dir = resolve(process.argv[2] ?? join(root, "out", "look"));
mkdirSync(dir, { recursive: true });

const dom = new JSDOM(fillPalette(readFileSync(join(root, "src", "renderer", "index.html"), "utf8")));
const doc = dom.window.document;
let exported = "";
const bridge = madeUpBridge(madeUpView(), { exportCheck: async (_name, html) => ((exported = html), { ok: true, data: { saved: false } }) });
const app = mountApp(doc, bridge);
mountSignIn(doc, bridge.upstox);
/** Every call answered, and what it brought drawn. */
const settled = async () => {
  await app.idle();
  await new Promise((r) => setTimeout(r, 0));
};
await settled();
doc.querySelector("#search").value = "MADEUP";
doc.querySelector("#search").dispatchEvent(new dom.window.Event("input"));
await settled();
doc.querySelector("button.pick").click();
await settled();
doc.querySelector('#tip input[value="breaking_out"]').checked = true;
doc.querySelector('#tip input[value="Friend"]').checked = true;
doc.querySelector("#tip textarea").value = "It has just broken out.";
doc.querySelector("#tip").dispatchEvent(new dom.window.Event("input"));
doc.querySelector(".export button").click();
await settled();
if (!exported) throw new Error("nothing was exported");

doc.querySelectorAll("script").forEach((s) => s.remove());
const DARK = "@media screen and (prefers-color-scheme:dark)";
const fixed = (html, mode) => {
  if (!html.includes(DARK)) throw new Error("the page has no dark palette to fix");
  return html.replace(DARK, mode === "dark" ? "@media screen" : "@media not all").replace("color-scheme:light dark", `color-scheme:${mode}`);
};
const files = { "export-example.html": exported };
for (const mode of ["light", "dark"]) {
  files[`screen-${mode}.html`] = fixed(dom.serialize(), mode);
  files[`export-${mode}.html`] = fixed(exported, mode);
}
files["index.html"] = `<!doctype html><html lang="en"><meta charset="utf-8"><title>TipCheck in light and dark</title>
<style>body{margin:8px;font:14px sans-serif}div{display:grid;grid-template-columns:1fr 1fr;gap:8px}iframe{width:100%;height:85vh;border:1px solid}</style>
<p>A made-up company. Left light, right dark: the screen, then the exported file. <a href="export-example.html">The exported file by itself</a> follows this computer's setting.</p>
<div>${["screen", "export"].flatMap((what) => ["light", "dark"].map((mode) => `<iframe title="${what}, ${mode}" src="${what}-${mode}.html"></iframe>`)).join("")}</div></html>
`;
for (const [name, text] of Object.entries(files)) writeFileSync(join(dir, name), text);
console.log(`Open ${join(dir, "index.html")} in a browser.`);
