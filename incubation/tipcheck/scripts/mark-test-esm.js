// tsconfig.test.json compiles every module the tests import (everything that does not need an
// Electron process or a browser) to out/test/ as plain ES module `.js`. Node only treats a `.js`
// file as an ES module if the nearest package.json above it says `"type": "module"`, and TipCheck's
// own package.json deliberately doesn't (electron-vite's main bundle is CommonJS). Dropping this
// one marker file scopes ESM to out/test/ alone - the trick Zook's scripts/mark-test-esm.js uses.
const fs = require("fs");
const path = require("path");

const dir = path.join(__dirname, "..", "out", "test");
fs.mkdirSync(dir, { recursive: true });
fs.writeFileSync(path.join(dir, "package.json"), JSON.stringify({ type: "module" }) + "\n");
