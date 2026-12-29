// The renderer's entry: mount the one screen and its Upstox sign-in over the preload bridge.
// Nothing else runs here.
import type { Bridge } from "../shared/api.js";
import { mountApp } from "./app.js";
import { mountSignIn } from "./signin.js";

const bridge = (window as unknown as { tipcheck: Bridge }).tipcheck;
mountApp(document, bridge);
mountSignIn(document, bridge.upstox);
