// What main answers the renderer about Upstox: one handler per channel. The renderer sends the app's
// keys once, through saveKeys; every answer it gets back is an `UpstoxState` (or a refusal in words),
// which carries no key, no authorization code and no token. No Electron import, so the tests drive
// these directly and check every answer for the secrets they must not carry.

import { CHANNELS, type Answer, type UpstoxState } from "../../shared/api.js";
import type { UpstoxSession } from "./session.js";

export interface UpstoxHandlers {
  [CHANNELS.upstoxState]: () => UpstoxState;
  [CHANNELS.upstoxSaveKeys]: (keys: unknown) => Answer<UpstoxState>;
  [CHANNELS.upstoxForgetKeys]: () => Promise<UpstoxState>;
  [CHANNELS.upstoxSignIn]: () => Promise<UpstoxState>;
  [CHANNELS.upstoxCancel]: () => Promise<UpstoxState>;
  [CHANNELS.upstoxSignOut]: () => UpstoxState;
}

export function makeUpstoxHandlers(session: UpstoxSession): UpstoxHandlers {
  return {
    [CHANNELS.upstoxState]: () => session.state(),
    [CHANNELS.upstoxSaveKeys]: (keys) => session.saveKeys(keys),
    [CHANNELS.upstoxForgetKeys]: () => session.forgetKeys(),
    [CHANNELS.upstoxSignIn]: () => session.signIn(),
    [CHANNELS.upstoxCancel]: () => session.cancel(),
    [CHANNELS.upstoxSignOut]: () => session.signOut(),
  };
}
