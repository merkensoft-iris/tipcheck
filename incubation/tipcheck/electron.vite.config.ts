import { resolve } from "path";
import { defineConfig, externalizeDepsPlugin } from "electron-vite";
import { fillPalette } from "./src/shared/palette";

// Zook's layout (trader-essence incubation/zook/electron.vite.config.ts): main and preload externalize
// every dependency; the renderer is a plain TypeScript page, no framework.
export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    build: { rollupOptions: { input: { index: resolve(__dirname, "src/main/index.ts") } } },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: { rollupOptions: { input: { index: resolve(__dirname, "src/preload/index.ts") } } },
  },
  renderer: {
    root: "src/renderer",
    // The page's colours are in it before it is drawn, from the one place they are written.
    plugins: [{ name: "tipcheck-palette", transformIndexHtml: { order: "pre", handler: fillPalette } }],
    build: { rollupOptions: { input: { index: resolve(__dirname, "src/renderer/index.html") } } },
  },
});
