// The one palette: no colour is written anywhere else, every text-on-background pair the styles use
// reads at 4.5 to 1 in both modes, and the window and the sign-in page follow the computer's setting.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { createServer } from "node:net";
import { join } from "node:path";
import { JSDOM } from "jsdom";
import { load, ROOT } from "./helpers.mjs";

const { PALETTE, PALETTE_MARK, fillPalette, paletteCss } = await load("src/shared/palette.js");
const { followTheme, windowColour } = await load("src/main/theme.js");
const { listenForCallback } = await load("src/main/upstox/callback.js");

const page = readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8");

test("no colour is written outside the palette", () => {
  const files = readdirSync(join(ROOT, "src"), { recursive: true }).filter((f) => /\.(ts|html|css)$/.test(f) && !f.endsWith("palette.ts"));
  assert.ok(files.length > 20);
  for (const file of files) {
    const text = readFileSync(join(ROOT, "src", file), "utf8");
    assert.doesNotMatch(text, /(?<!&)#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b|\b(?:rgb|hsl|hwb|lab|lch|oklab|oklch|color-mix|light-dark)a?\(/i, file);
  }
  // A named colour counts too: what a style sets a colour to is one of the palette's names, or none.
  for (const [, name, value] of page.matchAll(/[{;]\s*(color|background(?:-color)?|fill|stroke|border(?!-radius)(?:-[a-z]+)*|box-shadow|outline)\s*:\s*([^;}]+)/g)) {
    const left = value.replace(/var\(--[a-z-]+\)/g, "").replace(/\b(solid|dashed|dotted|inset|transparent|none)\b|[\d.]+(px)?|!important/g, "").trim();
    assert.equal(left, "", `${name}: ${value}`);
  }
  const used = new Set([...page.matchAll(/var\(--([a-z-]+)\)/g)].map((m) => m[1]));
  for (const mode of ["light", "dark"]) assert.deepEqual(Object.keys(PALETTE[mode]).filter((n) => !used.has(n)), [], `every ${mode} colour is used`);
  for (const name of used) assert.ok(PALETTE.light[name] && PALETTE.dark[name], `${name} has both values`);
});

const luminance = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

/** Every [text, background] the sheet can make. A rule with a fill of its own is that pair; any other
 * text stands on the page or on a panel. */
function pairs() {
  const pairs = new Map();
  const add = (text, back, rule) => pairs.set(`${text} on ${back}`, rule);
  const sheet = new JSDOM(page).window.document.getElementById("look").textContent.replace(/\/\*[\s\S]*?\*\//g, "");
  const colour = (body, names) => new RegExp(`(?:^|[;\\s])(?:${names})\\s*:\\s*var\\(--([a-z-]+)\\)`).exec(body)?.[1];
  for (const [, selector, body] of sheet.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const rule = selector.trim();
    if (/::before/.test(rule)) continue; // a dot: it holds no text, and words stand beside it
    const text = colour(body, "color") ?? (/\.lbl/.test(rule) ? colour(body, "fill") : undefined);
    const back = colour(body, "background");
    if (back && !["bg", "panel"].includes(back)) add(text ?? "ink", back, rule);
    else if (text) for (const on of back ? [back] : ["bg", "panel"]) add(text, on, rule);
  }
  return pairs;
}

test("every text-on-background pair the styles use is 4.5 to 1 or more, in both modes", () => {
  const all = pairs();
  for (const known of ["ink on bg", "mute on panel", "na on panel", "loss on panel", "acc on panel", "ink on na-bg", "na on na-bg", "win on win-bg", "ink on line", "on-acc on acc"]) assert.ok(all.has(known), `${known} is found`);
  for (const [pair, rule] of all) {
    const [text, back] = pair.split(" on ");
    for (const mode of ["light", "dark"]) {
      const ratio = contrast(PALETTE[mode][text], PALETTE[mode][back]);
      assert.ok(ratio >= 4.5, `${mode}: ${pair} (${rule}) is ${ratio.toFixed(2)} to 1`);
    }
  }
});

test("the page takes the palette at its one mark, switched by the setting, and light on paper", () => {
  const filled = fillPalette(page);
  assert.ok(!filled.includes(PALETTE_MARK));
  assert.ok(filled.includes(paletteCss()));
  assert.match(paletteCss(), /^:root\{color-scheme:light dark;--bg:#ffffff;.*@media screen and \(prefers-color-scheme:dark\)\{:root\{--bg:#0f1115;/);
  assert.throws(() => fillPalette("<style></style>"), /exactly once/);
});

test("the window starts in the setting's colour and follows it while the app is open", () => {
  let changed;
  const theme = { shouldUseDarkColors: false, on: (event, fn) => { assert.equal(event, "updated"); changed = fn; } };
  const painted = [];
  let win = { isDestroyed: () => false, setBackgroundColor: (c) => painted.push(c) };
  assert.equal(windowColour(theme), PALETTE.light.bg, "a light computer does not start dark");
  followTheme(theme, () => win);
  theme.shouldUseDarkColors = true;
  changed();
  theme.shouldUseDarkColors = false;
  changed();
  assert.deepEqual(painted, [PALETTE.dark.bg, PALETTE.light.bg]);
  win = { isDestroyed: () => true, setBackgroundColor: () => assert.fail("a closed window is left alone") };
  changed();
  win = null;
  changed();
  const main = readFileSync(join(ROOT, "src", "main", "index.ts"), "utf8");
  assert.match(main, /backgroundColor: windowColour\(nativeTheme\)/);
  assert.match(main, /followTheme\(nativeTheme, \(\) => win\)/);
});

test("the sign-in page has the same palette", async () => {
  const port = await new Promise((resolve) => {
    const probe = createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
  const url = new URL(`http://127.0.0.1:${port}/cb`);
  const listener = await listenForCallback(url, async () => ({ status: 200, title: "<b>", message: "done" }));
  try {
    const html = await (await fetch(url)).text();
    assert.ok(html.includes(paletteCss()));
    assert.match(html, /color:var\(--ink\);background:var\(--bg\)/);
    assert.ok(html.includes("&#60;b&#62;"));
  } finally {
    await listener.close();
  }
});
