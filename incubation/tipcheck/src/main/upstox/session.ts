// The Upstox sign-in, as main runs it. Main alone holds the app's keys and the access token; what it
// hands the renderer is `UpstoxState` - signed in or not, whose account, until when - and nothing
// else. The sidecar gets the token alone, in one header of each price refresh (main/pull.ts).
//
// A sign-in: listen on the redirect URL's loopback port, open Upstox's dialog in the system browser
// with a fresh state, take the one redirect that carries that state, exchange its code, read the
// profile once to confirm whose account it is, and seal the token in the keychain. The token ends at
// the next 03:30 IST; from then on the state says signed out and asks for a new sign-in.
//
// No Electron import: the keychain, the browser, fetch and the clock are injected, so the tests run
// the whole flow against a fake Upstox.

import type { Answer, UpstoxState } from "../../shared/api.js";
import { listenForCallback, type CallbackListener, type CallbackPage } from "./callback.js";
import {
  DEFAULT_REDIRECT_URI,
  LOGIN_TIMEOUT_MS,
  LoginState,
  SignInRefused,
  authorizeUrl,
  checkKeys,
  checkRedirectUri,
  exchangeCode,
  istIso,
  readProfile,
  tokenExpiry,
  type AppKeys,
  type UpstoxFetch,
} from "./oauth.js";
import type { Vault } from "./vault.js";

/** Development only: the app's keys from the environment instead of the keychain. Never passed to the sidecar. */
export const ENV_CLIENT_ID = "TIPCHECK_UPSTOX_CLIENT_ID";
export const ENV_CLIENT_SECRET = "TIPCHECK_UPSTOX_CLIENT_SECRET";
export const ENV_REDIRECT_URI = "TIPCHECK_UPSTOX_REDIRECT_URI";

/** What the keychain holds for a signed-in session. */
interface Signed {
  accessToken: string;
  userId: string;
  userName: string | null;
  issuedAt: number;
  expiresAt: number;
}

export interface SessionDeps {
  vault: Vault;
  fetch: UpstoxFetch;
  /** Opens a URL in the user's own browser (Electron's shell.openExternal). */
  openExternal(url: string): Promise<void>;
  packaged: boolean;
  env: Record<string, string | undefined>;
  now?: () => number;
  onChange?: (state: UpstoxState) => void;
  loginTimeoutMs?: number;
}

interface Pending {
  state: LoginState;
  keys: AppKeys;
  listener: CallbackListener | null;
  timer: ReturnType<typeof setTimeout>;
  done: boolean;
}

export class UpstoxSession {
  private readonly now: () => number;
  private signed: Signed | null | undefined = undefined;
  private pending: Pending | null = null;
  private endedAt: number | null = null;
  private error: string | null = null;
  private expiryTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly deps: SessionDeps) {
    this.now = deps.now ?? Date.now;
  }

  // --- what the renderer is told ---------------------------------------------------------------

  state(): UpstoxState {
    const signed = this.current();
    const keys = this.keys();
    return {
      keys: keys.source,
      keychainProblem: this.deps.vault.problem(),
      redirectUri: keys.keys?.redirectUri ?? DEFAULT_REDIRECT_URI,
      phase: this.pending ? "waiting" : signed ? "signed_in" : "signed_out",
      account: signed ? { userId: signed.userId, userName: signed.userName } : null,
      expiresAt: signed ? istIso(signed.expiresAt) : null,
      endedAt: !signed && this.endedAt !== null ? istIso(this.endedAt) : null,
      error: this.error,
    };
  }

  /**
   * The access token, for main's price refresh and nothing else (main/pull.ts); null when signed out
   * or past the session's end. Read it at the moment of the call and do not keep it.
   */
  tokenForRefresh(): string | null {
    return this.current()?.accessToken ?? null;
  }

  // --- the app's keys ------------------------------------------------------------------------------

  saveKeys(input: unknown): Answer<UpstoxState> {
    if (this.keys().source === "environment") {
      return { ok: false, error: "refused", reason: `the keys come from ${ENV_CLIENT_ID} in this run` };
    }
    const keys = checkKeys(input);
    if (typeof keys === "string") return { ok: false, error: "bad_request", reason: keys };
    const problem = this.deps.vault.problem();
    if (problem) return { ok: false, error: "no_keychain", reason: problem };
    this.deps.vault.write("upstox-keys", JSON.stringify(keys));
    this.error = null;
    return { ok: true, data: this.changed() };
  }

  /** Removes the saved keys, and the session with them. */
  async forgetKeys(): Promise<UpstoxState> {
    await this.stopPending();
    this.deps.vault.remove("upstox-keys");
    this.dropSession();
    this.endedAt = null;
    this.error = null;
    return this.changed();
  }

  // --- sign-in and sign-out ----------------------------------------------------------------------------

  /** Starts a sign-in and answers once the browser is opened; the outcome arrives through onChange. */
  async signIn(): Promise<UpstoxState> {
    await this.stopPending();
    this.error = null;
    this.endedAt = null;
    const { keys } = this.keys();
    if (!keys) return this.fail("Add the Upstox app's API key and secret first.");
    const problem = this.deps.vault.problem();
    if (problem) return this.fail(`Nothing can be kept in the keychain: ${problem}.`);
    const redirect = checkRedirectUri(keys.redirectUri);
    if (typeof redirect === "string") return this.fail(`The saved ${redirect.replace(/^the /, "")}.`);

    const pending: Pending = {
      state: new LoginState(this.now, this.deps.loginTimeoutMs ?? LOGIN_TIMEOUT_MS),
      keys,
      listener: null,
      timer: setTimeout(() => void this.lapse(pending), this.deps.loginTimeoutMs ?? LOGIN_TIMEOUT_MS),
      done: false,
    };
    pending.timer.unref?.();
    this.pending = pending;
    try {
      pending.listener = await listenForCallback(redirect, (query) => this.callback(pending, query));
    } catch (err) {
      this.clearPending(pending);
      return this.fail(`TipCheck could not listen for Upstox's answer: ${err instanceof Error ? err.message : String(err)}.`);
    }
    if (this.pending !== pending) {
      await pending.listener.close();
      return this.state();
    }
    this.changed();
    try {
      await this.deps.openExternal(authorizeUrl(keys, pending.state.value));
    } catch {
      await this.finish(pending);
      return this.fail("TipCheck could not open your browser for the Upstox sign-in.");
    }
    return this.state();
  }

  async cancel(): Promise<UpstoxState> {
    await this.stopPending();
    return this.changed();
  }

  signOut(): UpstoxState {
    this.dropSession();
    this.endedAt = null;
    this.error = null;
    return this.changed();
  }

  /** Stops listening (quitting). The sealed session stays for the next start. */
  async dispose(): Promise<void> {
    await this.stopPending();
    if (this.expiryTimer) clearTimeout(this.expiryTimer);
  }

  // --- the redirect ------------------------------------------------------------------------------------

  private async callback(pending: Pending, query: URLSearchParams): Promise<CallbackPage> {
    if (pending.done || this.pending !== pending) {
      return page(410, "This sign-in is over", "Start the sign-in again from TipCheck.");
    }
    // A redirect without this sign-in's state was not started by TipCheck: refused, and the real one
    // can still arrive.
    if (!pending.state.take(query.get("state"))) {
      return page(400, "Not TipCheck's sign-in", "This link was not started by TipCheck, or it has expired. Start the sign-in again from TipCheck.");
    }
    const code = query.get("code");
    if (!code) {
      void this.finish(pending);
      this.fail("Upstox did not sign you in (the sign-in was declined or cancelled).");
      return page(400, "Not signed in", "Upstox did not sign you in. Return to TipCheck to try again.");
    }
    try {
      const exchanged = await exchangeCode(this.deps.fetch, pending.keys, code);
      const profile = await readProfile(this.deps.fetch, exchanged.accessToken);
      if (exchanged.userId && exchanged.userId.toUpperCase() !== profile.userId.toUpperCase()) {
        throw new SignInRefused("profile_mismatch", "Upstox's profile named a different user than its sign-in.");
      }
      if (this.pending !== pending) return page(410, "This sign-in is over", "Start the sign-in again from TipCheck.");
      const issuedAt = this.now();
      this.keep({ accessToken: exchanged.accessToken, userId: profile.userId, userName: profile.userName, issuedAt, expiresAt: tokenExpiry(issuedAt) });
      void this.finish(pending);
      this.endedAt = null;
      this.error = null;
      this.changed();
      return page(200, "Signed in to Upstox", `Signed in as ${profile.userName ?? profile.userId}. You can close this tab and return to TipCheck.`);
    } catch (err) {
      void this.finish(pending);
      this.fail(err instanceof SignInRefused ? err.message : "TipCheck could not finish the Upstox sign-in.");
      return page(502, "Not signed in", "TipCheck could not finish the sign-in. Return to TipCheck to see why.");
    }
  }

  private async lapse(pending: Pending): Promise<void> {
    if (this.pending !== pending) return;
    await this.finish(pending);
    this.fail("The Upstox sign-in was not finished within five minutes. Start it again when you are ready.");
  }

  // --- bookkeeping -----------------------------------------------------------------------------------

  private keys(): { source: UpstoxState["keys"]; keys: AppKeys | null } {
    const env = this.deps.env;
    if (!this.deps.packaged && (env[ENV_CLIENT_ID] || env[ENV_CLIENT_SECRET])) {
      const keys = checkKeys({ clientId: env[ENV_CLIENT_ID], clientSecret: env[ENV_CLIENT_SECRET], redirectUri: env[ENV_REDIRECT_URI] || DEFAULT_REDIRECT_URI });
      return { source: "environment", keys: typeof keys === "string" ? null : keys };
    }
    const raw = this.deps.vault.read("upstox-keys");
    if (!raw) return { source: "none", keys: null };
    try {
      const keys = checkKeys(JSON.parse(raw));
      if (typeof keys !== "string") return { source: "keychain", keys };
    } catch {
      // fall through: unreadable keys are as good as none
    }
    this.deps.vault.remove("upstox-keys");
    return { source: "none", keys: null };
  }

  /** The signed-in session, or null; a session past its end is removed here and remembered as ended. */
  private current(): Signed | null {
    if (this.signed === undefined) this.signed = this.load();
    if (this.signed && this.now() >= this.signed.expiresAt) {
      this.endedAt = this.signed.expiresAt;
      this.dropSession();
    }
    if (this.signed) this.watchExpiry(this.signed);
    return this.signed;
  }

  private load(): Signed | null {
    const raw = this.deps.vault.read("upstox-session");
    if (!raw) return null;
    try {
      const s = JSON.parse(raw) as Signed;
      if (typeof s.accessToken === "string" && typeof s.userId === "string" && Number.isFinite(s.expiresAt)) return s;
    } catch {
      // unreadable: dropped below
    }
    this.deps.vault.remove("upstox-session");
    return null;
  }

  private keep(signed: Signed): void {
    this.deps.vault.write("upstox-session", JSON.stringify(signed));
    this.signed = signed;
    if (this.expiryTimer) clearTimeout(this.expiryTimer);
    this.expiryTimer = null;
  }

  private dropSession(): void {
    this.deps.vault.remove("upstox-session");
    this.signed = null;
    if (this.expiryTimer) clearTimeout(this.expiryTimer);
    this.expiryTimer = null;
  }

  private watchExpiry(signed: Signed): void {
    if (this.expiryTimer) return;
    const wait = Math.min(Math.max(signed.expiresAt - this.now(), 0) + 1000, 2 ** 31 - 1);
    this.expiryTimer = setTimeout(() => {
      this.expiryTimer = null;
      this.changed();
    }, wait);
    this.expiryTimer.unref?.();
  }

  private async stopPending(): Promise<void> {
    if (this.pending) await this.finish(this.pending);
  }

  /** Ends a pending sign-in. Inside the redirect's own answer it is not awaited: closing waits for that page. */
  private async finish(pending: Pending): Promise<void> {
    pending.done = true;
    this.clearPending(pending);
    await pending.listener?.close();
  }

  private clearPending(pending: Pending): void {
    clearTimeout(pending.timer);
    if (this.pending === pending) this.pending = null;
  }

  private fail(message: string): UpstoxState {
    this.error = message;
    return this.changed();
  }

  private changed(): UpstoxState {
    const state = this.state();
    this.deps.onChange?.(state);
    return state;
  }
}

const page = (status: number, title: string, message: string): CallbackPage => ({ status, title, message });
