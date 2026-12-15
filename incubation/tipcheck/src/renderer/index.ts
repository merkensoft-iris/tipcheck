// The renderer's entry: mount the one screen over the preload bridge. Nothing else runs here.
import type { Bridge } from "../shared/api.js";
import { mountApp } from "./app.js";

mountApp(document, (window as unknown as { tipcheck: Bridge }).tipcheck);
