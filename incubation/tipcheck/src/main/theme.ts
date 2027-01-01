// The window's own background, which shows before the page has drawn and while the window is resized:
// the palette's, for the computer's light or dark setting, also when that changes while the app is
// open. The page follows the same setting by itself. No Electron import, so the tests drive it.

import { PALETTE } from "../shared/palette.js";

/** The part of Electron's nativeTheme read here. */
export interface Theme {
  readonly shouldUseDarkColors: boolean;
  on(event: "updated", fn: () => void): unknown;
}

export interface Painted {
  isDestroyed(): boolean;
  setBackgroundColor(colour: string): void;
}

export const windowColour = (theme: Theme): string => PALETTE[theme.shouldUseDarkColors ? "dark" : "light"].bg;

/** Repaint the window, when there is one, each time the setting changes. */
export function followTheme(theme: Theme, current: () => Painted | null): void {
  theme.on("updated", () => {
    const win = current();
    if (win && !win.isDestroyed()) win.setBackgroundColor(windowColour(theme));
  });
}
