// Upstox's OAuth 2 authorization-code flow, the parts with no Electron in them: the app's keys and
// their checks, the sign-in's state, the dialog URL, the two calls a sign-in makes (the code
// exchange, then one profile read to confirm whose account it is), and when the token ends.
//
// Upstox's v2 login (the same endpoints trader-essence's gateway/src/gateway/broker_login.py uses):
//   GET  https://api.upstox.com/v2/login/authorization/dialog   in the user's own browser
//   POST https://api.upstox.com/v2/login/authorization/token    code -> access token
//   GET  https://api.upstox.com/v2/user/profile                 confirms the login, once, at sign-in
// Upstox takes no PKCE: the defence against a forged redirect is OAuth's `state`, random, single-use,
// short-lived and compared in constant time. Every refusal names what failed, never a value.

import { randomBytes, timingSafeEqual } from "node:crypto";

export const UPSTOX_API = "https://api.upstox.com";
export const DIALOG_PATH = "/v2/login/authorization/dialog";
export const TOKEN_PATH = "/v2/login/authorization/token";
export const PROFILE_PATH = "/v2/user/profile";

/** The redirect URL to register on the Upstox app, unless the user picks another loopback one. */
export const DEFAULT_REDIRECT_URI = "http://127.0.0.1:47615/upstox/callback";

/** How long a started sign-in waits for the browser to come back. */
export const LOGIN_TIMEOUT_MS = 5 * 60_000;

/** How long either Upstox call may take. */
export const CALL_TIMEOUT_MS = 20_000;

/** The app's own Upstox keys (the developer app the user made). Main and the keychain only. */
export interface AppKeys {
  clientId: string;
  clientSecret: string;
  redirectUri: string;
}

/** A sign-in that could not finish. `message` is for the screen and never carries a key, code or token. */
export class SignInRefused extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

// --- the keys --------------------------------------------------------------------------------------

const KEY_ID = /^[A-Za-z0-9._-]{1,128}$/;
const SECRET = /^[\x21-\x7e]{1,256}$/;

/** The redirect URL as a loopback address main can listen on, or why it is not one. */
export function checkRedirectUri(text: unknown): URL | string {
  if (typeof text !== "string" || !text.trim()) return "the redirect URL is empty";
  if (text.length > 200) return "the redirect URL is longer than 200 characters";
  let url: URL;
  try {
    url = new URL(text.trim());
  } catch {
    return "the redirect URL is not a URL";
  }
  if (url.protocol !== "http:") return "the redirect URL must start with http:// (it is answered on this computer)";
  if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
    return "the redirect URL must be on 127.0.0.1 or localhost, so this computer answers it";
  }
  const port = Number(url.port);
  if (!url.port || !Number.isInteger(port) || port < 1024 || port > 65535) {
    return "the redirect URL must name a port from 1024 to 65535";
  }
  if (url.username || url.password || url.search || url.hash) {
    return "the redirect URL must have no user, query or fragment";
  }
  return url;
}

/** The keys the form sent, trimmed and checked, or why they were refused. The reason never echoes them. */
export function checkKeys(input: unknown): AppKeys | string {
  if (!input || typeof input !== "object") return "no keys were sent";
  const { clientId, clientSecret, redirectUri } = input as Record<string, unknown>;
  if (typeof clientId !== "string" || !KEY_ID.test(clientId.trim())) {
    return "the API key should be the app's key from Upstox: letters, digits, '-', '_' or '.', at most 128";
  }
  if (typeof clientSecret !== "string" || !SECRET.test(clientSecret.trim())) {
    return "the API secret should be the app's secret from Upstox, with no spaces, at most 256 characters";
  }
  const redirect = checkRedirectUri(redirectUri);
  if (typeof redirect === "string") return redirect;
  return { clientId: clientId.trim(), clientSecret: clientSecret.trim(), redirectUri: (redirectUri as string).trim() };
}

// --- the state ---------------------------------------------------------------------------------------

/**
 * One sign-in's OAuth `state`: 32 random bytes, good for `ttlMs`, and spent the first time it matches.
 * A redirect that does not carry it is not the sign-in TipCheck started.
 */
export class LoginState {
  readonly value = randomBytes(32).toString("base64url");
  private readonly expires: number;
  private spent = false;

  constructor(
    private readonly now: () => number,
    ttlMs = LOGIN_TIMEOUT_MS,
  ) {
    this.expires = now() + ttlMs;
  }

  /** True once, for the state this sign-in sent, before it lapses. */
  take(candidate: unknown): boolean {
    if (this.spent || this.now() >= this.expires || typeof candidate !== "string") return false;
    const a = Buffer.from(candidate);
    const b = Buffer.from(this.value);
    if (a.length !== b.length || !timingSafeEqual(a, b)) return false;
    this.spent = true;
    return true;
  }
}

/** Where the user's own browser goes to sign in. */
export function authorizeUrl(keys: AppKeys, state: string): string {
  const query = new URLSearchParams({
    response_type: "code",
    client_id: keys.clientId,
    redirect_uri: keys.redirectUri,
    state,
  });
  return `${UPSTOX_API}${DIALOG_PATH}?${query}`;
}

// --- the two calls -------------------------------------------------------------------------------------

export type UpstoxFetch = (
  url: string,
  init: { method: string; headers: Record<string, string>; body?: string; signal?: AbortSignal },
) => Promise<{ status: number; json(): Promise<unknown> }>;

export interface Exchanged {
  accessToken: string;
  /** The user id the exchange named, when it named one; the profile read must agree with it. */
  userId: string | null;
}

export interface Profile {
  userId: string;
  userName: string | null;
}

async function call(fetch: UpstoxFetch, what: string, url: string, init: Parameters<UpstoxFetch>[1]) {
  let response: Awaited<ReturnType<UpstoxFetch>>;
  try {
    response = await fetch(url, { ...init, signal: AbortSignal.timeout(CALL_TIMEOUT_MS) });
  } catch (err) {
    const name = err instanceof Error ? err.name : "error";
    throw new SignInRefused("upstox_unreachable", `Upstox did not answer the ${what} (${name}).`);
  }
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (response.status !== 200 || !body || typeof body !== "object") {
    throw new SignInRefused("upstox_refused", `Upstox refused the ${what} (${response.status}${upstoxErrors(body)}).`);
  }
  return body as Record<string, unknown>;
}

/** Upstox's own error codes from an error body, e.g. ", UDAPI100016": codes only, never a value. */
function upstoxErrors(body: unknown): string {
  const errors = body && typeof body === "object" ? (body as { errors?: unknown }).errors : null;
  if (!Array.isArray(errors)) return "";
  const codes = errors
    .map((e) => (e && typeof e === "object" ? (e as Record<string, unknown>).errorCode ?? (e as Record<string, unknown>).error_code : null))
    .filter((c): c is string => typeof c === "string" && /^[A-Za-z0-9_-]{1,40}$/.test(c));
  return codes.length ? `, ${codes.slice(0, 3).join(", ")}` : "";
}

/** The code the redirect brought, exchanged for the access token. */
export async function exchangeCode(fetch: UpstoxFetch, keys: AppKeys, code: string): Promise<Exchanged> {
  const body = await call(fetch, "sign-in", `${UPSTOX_API}${TOKEN_PATH}`, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      code,
      client_id: keys.clientId,
      client_secret: keys.clientSecret,
      redirect_uri: keys.redirectUri,
      grant_type: "authorization_code",
    }).toString(),
  });
  const accessToken = body.access_token;
  if (typeof accessToken !== "string" || !accessToken) {
    throw new SignInRefused("upstox_no_token", "Upstox finished the sign-in but gave no access token.");
  }
  const userId = typeof body.user_id === "string" && body.user_id.trim() ? body.user_id.trim() : null;
  return { accessToken, userId };
}

/** The one read call this slice makes: whose account the new token is. */
export async function readProfile(fetch: UpstoxFetch, accessToken: string): Promise<Profile> {
  const body = await call(fetch, "profile read", `${UPSTOX_API}${PROFILE_PATH}`, {
    method: "GET",
    headers: { Accept: "application/json", Authorization: `Bearer ${accessToken}` },
  });
  const data = body.data as Record<string, unknown> | undefined;
  const userId = data && typeof data.user_id === "string" ? data.user_id.trim() : "";
  if (body.status !== "success" || !userId) {
    throw new SignInRefused("upstox_no_profile", "Upstox signed you in but its profile named no user.");
  }
  const name = typeof data?.user_name === "string" ? data.user_name.trim().slice(0, 80) : "";
  return { userId: userId.slice(0, 40), userName: name || null };
}

// --- when the token ends -------------------------------------------------------------------------------

const IST_MS = (5 * 60 + 30) * 60_000;
const DAY_MS = 86_400_000;
const END_OF_SESSION_MS = (3 * 60 + 30) * 60_000;

/**
 * When an Upstox token issued at `issuedMs` stops working: Upstox ends every token at 03:30 IST,
 * whenever it was issued - the next 03:30 IST after the sign-in.
 */
export function tokenExpiry(issuedMs: number): number {
  const istMidnight = Math.floor((issuedMs + IST_MS) / DAY_MS) * DAY_MS - IST_MS;
  const sameDay = istMidnight + END_OF_SESSION_MS;
  return issuedMs < sameDay ? sameDay : sameDay + DAY_MS;
}

/** A time as ISO 8601 in IST, the repository's convention: "2026-12-18T03:30:00+05:30". */
export function istIso(ms: number): string {
  return new Date(ms + IST_MS).toISOString().replace(/\.\d{3}Z$/, "+05:30");
}
