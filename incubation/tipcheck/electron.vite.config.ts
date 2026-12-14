import { resolve } from "path";
import { defineConfig, externalizeDepsPlugin } from "electron-vite";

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
    build: { rollupOptions: { input: { index: resolve(__dirname, "src/renderer/index.html") } } },
  },
});
