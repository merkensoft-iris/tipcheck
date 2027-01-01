// TipCheck's one palette: every colour in the app is written here and nowhere else. The page
// (renderer/index.html, filled in by the build), the window's own background (main/theme.ts), the
// sign-in page (main/upstox/callback.ts) and an exported check (renderer/export.ts) all read it.
//
// The base is Zook's: its light pages, and its Day review in dark. The fill of a notice in dark
// (`na-bg`), which Zook has none of, is a sister app's. Two dark values are TipCheck's own, because
// text in them fell under 4.5 to 1: `loss` (Zook's red, a shade lighter) and `on-acc` (words on an
// accent button, where white was 2.8). tests/palette.test.mjs works out the contrast of every pair
// the styles use.

export type Mode = "light" | "dark";

export const PALETTE = {
  light: {
    bg: "#ffffff", panel: "#f6f8fa", line: "#d1d9e0", ink: "#1f2328", mute: "#59636e",
    acc: "#0969da", "on-acc": "#ffffff", win: "#1a7f37", loss: "#cf222e", na: "#9a6700",
    "na-bg": "#fff8c5", "win-bg": "#dafbe1", faint: "#8c959f",
  },
  dark: {
    bg: "#0f1115", panel: "#171a21", line: "#2a2f3a", ink: "#e6e8ee", mute: "#8b93a7",
    acc: "#5b9cff", "on-acc": "#0f1115", win: "#2fbf71", loss: "#e84f54", na: "#c9a227",
    "na-bg": "#3a331e", "win-bg": "#12301f", faint: "#6b7280",
  },
} as const;

const names = (mode: Mode) => Object.entries(PALETTE[mode]).map(([name, value]) => `--${name}:${value}`).join(";");

/** The palette as CSS names, switched by the computer's setting. Paper is always the light one. */
export function paletteCss(): string {
  return `:root{color-scheme:light dark;${names("light")}}@media screen and (prefers-color-scheme:dark){:root{${names("dark")}}}@media print{:root{color-scheme:light}}`;
}

/** Where index.html takes the palette. */
export const PALETTE_MARK = "/* the palette: src/shared/palette.ts */";

/** index.html with its palette in it: the build's step (electron.vite.config.ts), and the tests'. */
export function fillPalette(html: string): string {
  if (html.split(PALETTE_MARK).length !== 2) throw new Error("index.html must have the palette's mark exactly once");
  return html.replace(PALETTE_MARK, () => paletteCss());
}
