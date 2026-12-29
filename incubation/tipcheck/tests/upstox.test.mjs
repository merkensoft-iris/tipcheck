// The Upstox sign-in, with Upstox faked: the OAuth state check, the keys' checks, the token sealed in
// the keychain and its 03:30 IST end, the whole flow through the real loopback listener (the test
// plays the browser), and the IPC surface - nothing the renderer is handed, by answer or by push,
// carries the app's keys, the authorization code or the token. No call leaves this machine: the
// Upstox calls go to a fake fetch, and the browser's redirect is a request to 127.0.0.1.
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:net";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { JSDOM } from "jsdom";
import { load, ROOT, tempDir, waitFor } from "./helpers.mjs";

const oauth = await load("src/main/upstox/oauth.js");
const { Vault } = await load("src/main/upstox/vault.js");
const { UpstoxSession } = await load("src/main/upstox/session.js");
const { makeUpstoxHandlers } = await load("src/main/upstox/handlers.js");
const { CHANNELS } = await load("src/shared/api.js");
const { sidecarEnv } = await load("src/main/sidecar/launch.js");
const { mountSignIn, istWhen } = await load("src/renderer/signin.js");

const CLIENT_ID = "app-key-1f3a9c";
const CLIENT_SECRET = "s3cr3t-NOT-FOR-THE-RENDERER";
const CODE = "auth-code-XYZ123";
const TOKEN = "eyJ0eXAi.access-token-ABCDEF.sig";
const SECRETS = [CLIENT_ID, CLIENT_SECRET, CODE, TOKEN];

// 11:30 IST on 17 Dec 2026.
const T0 = Date.parse("2026-12-17T06:00:00Z");

/** safeStorage's stand-in: sealed bytes that do not contain the plain text. */
const fakeSeal = (over = {}) => ({
  isEncryptionAvailable: () => true,
  encryptString: (s) => Buffer.concat([Buffer.from("SEALED:"), Buffer.from(s, "utf8").map((b) => b ^ 0x5a)]),
  decryptString: (b) => {
    if (b.subarray(0, 7).toString() !== "SEALED:") throw new Error("not sealed by this keychain");
    return Buffer.from(b.subarray(7).map((x) => x ^ 0x5a)).toString("utf8");
  },
  ...over,
});

async function freePort() {
  const srv = createServer();
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const { port } = srv.address();
  await new Promise((r) => srv.close(r));
  return port;
}

/** A fake Upstox: records every call; answers the exchange and the profile as told. */
function fakeUpstox({ exchange, profile } = {}) {
  const calls = [];
  const fetch = async (url, init) => {
    calls.push({ url, init });
    const reply = (status, body) => ({ status, json: async () => body });
    if (url === `${oauth.UPSTOX_API}${oauth.TOKEN_PATH}`) {
      return exchange ? exchange(init) : reply(200, { access_token: TOKEN, user_id: "AB1234", user_name: "Asha Rao", email: "a@example.invalid" });
    }
    if (url === `${oauth.UPSTOX_API}${oauth.PROFILE_PATH}`) {
      return profile ? profile(init) : reply(200, { status: "success", data: { user_id: "AB1234", user_name: "Asha Rao", email: "a@example.invalid" } });
    }
    return reply(404, {});
  };
  return { fetch, calls };
}

const sessions = [];
afterEach(async () => {
  while (sessions.length) await sessions.pop().dispose();
});

async function setup({ upstox = fakeUpstox(), seal = fakeSeal(), env = {}, packaged = false, platform = "darwin", clock, loginTimeoutMs } = {}) {
  const dir = join(tempDir("upstox"), "credentials");
  const port = await freePort();
  const redirectUri = `http://127.0.0.1:${port}/upstox/callback`;
  const opened = [];
  const pushed = [];
  const now = { t: T0 };
  const session = new UpstoxSession({
    vault: new Vault(dir, seal, platform),
    fetch: upstox.fetch,
    openExternal: async (url) => void opened.push(url),
    packaged,
    env,
    now: clock ?? (() => now.t),
    onChange: (s) => pushed.push(s),
    loginTimeoutMs,
  });
  sessions.push(session);
  const handlers = makeUpstoxHandlers(session);
  return { dir, port, redirectUri, opened, pushed, now, session, handlers, upstox };
}

/** The browser coming back to the redirect URL. */
async function redirectBack(redirectUri, params) {
  const res = await fetch(`${redirectUri}?${new URLSearchParams(params)}`);
  return { status: res.status, text: await res.text() };
}

const stateOf = (url) => new URL(url).searchParams.get("state");

function assertNoSecrets(value, what) {
  const text = JSON.stringify(value);
  for (const s of SECRETS) assert.ok(!text.includes(s), `${what} carries a secret (${s.slice(0, 8)}…)`);
}

async function signedIn(t) {
  await t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
  await t.handlers[CHANNELS.upstoxSignIn]();
  const page = await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
  assert.equal(page.status, 200, page.text);
  return page;
}

// --- the pieces ------------------------------------------------------------------------------------

test("the dialog URL carries the app's key, its redirect and the state, and nothing secret", () => {
  const keys = { clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: "http://127.0.0.1:47615/upstox/callback" };
  const url = new URL(oauth.authorizeUrl(keys, "st"));
  assert.equal(url.origin + url.pathname, "https://api.upstox.com/v2/login/authorization/dialog");
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    response_type: "code",
    client_id: CLIENT_ID,
    redirect_uri: "http://127.0.0.1:47615/upstox/callback",
    state: "st",
  });
  assert.ok(!url.toString().includes(CLIENT_SECRET));
});

test("a state is random, matches once, refuses a near miss and lapses", () => {
  const now = { t: 0 };
  const a = new oauth.LoginState(() => now.t, 1000);
  const b = new oauth.LoginState(() => now.t, 1000);
  assert.notEqual(a.value, b.value);
  assert.ok(a.value.length >= 43);
  assert.equal(a.take(a.value.slice(0, -1) + (a.value.endsWith("A") ? "B" : "A")), false);
  assert.equal(a.take(a.value.slice(1)), false);
  assert.equal(a.take(undefined), false);
  assert.equal(a.take(null), false);
  assert.equal(a.take(a.value), true);
  assert.equal(a.take(a.value), false, "single use");
  now.t = 1000;
  assert.equal(b.take(b.value), false, "lapsed");
});

test("the redirect URL must be a loopback http address with a port", () => {
  for (const ok of ["http://127.0.0.1:47615/upstox/callback", "http://localhost:5000/cb"]) {
    assert.ok(oauth.checkRedirectUri(ok) instanceof URL, ok);
  }
  for (const bad of [
    "https://127.0.0.1:47615/cb",
    "http://example.com:47615/cb",
    "http://192.168.1.4:47615/cb",
    "http://127.0.0.1/cb",
    "http://127.0.0.1:80/cb",
    "http://127.0.0.1:47615/cb?x=1",
    "http://u:p@127.0.0.1:47615/cb",
    "not a url",
    "",
    42,
  ]) {
    assert.equal(typeof oauth.checkRedirectUri(bad), "string", String(bad));
  }
});

test("the keys are checked, and a refusal never repeats them", () => {
  const good = oauth.checkKeys({ clientId: ` ${CLIENT_ID} `, clientSecret: CLIENT_SECRET, redirectUri: oauth.DEFAULT_REDIRECT_URI });
  assert.deepEqual(good, { clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: oauth.DEFAULT_REDIRECT_URI });
  for (const bad of [
    null,
    "keys",
    { clientId: "", clientSecret: CLIENT_SECRET, redirectUri: oauth.DEFAULT_REDIRECT_URI },
    { clientId: "has space", clientSecret: CLIENT_SECRET, redirectUri: oauth.DEFAULT_REDIRECT_URI },
    { clientId: CLIENT_ID, clientSecret: "two words", redirectUri: oauth.DEFAULT_REDIRECT_URI },
    { clientId: CLIENT_ID, clientSecret: "x".repeat(257), redirectUri: oauth.DEFAULT_REDIRECT_URI },
    { clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: "https://evil.example/cb" },
  ]) {
    const reason = oauth.checkKeys(bad);
    assert.equal(typeof reason, "string");
    assertNoSecrets(reason, "the refusal");
  }
});

test("a token ends at the next 03:30 IST, and times read in IST", () => {
  const at = (iso) => oauth.istIso(oauth.tokenExpiry(Date.parse(iso)));
  assert.equal(at("2026-12-17T11:30:00+05:30"), "2026-12-18T03:30:00+05:30");
  assert.equal(at("2026-12-17T23:59:00+05:30"), "2026-12-18T03:30:00+05:30");
  assert.equal(at("2026-12-18T00:10:00+05:30"), "2026-12-18T03:30:00+05:30");
  assert.equal(at("2026-12-18T03:29:59+05:30"), "2026-12-18T03:30:00+05:30");
  assert.equal(at("2026-12-18T03:30:00+05:30"), "2026-12-19T03:30:00+05:30");
  assert.equal(at("2026-12-31T20:00:00+05:30"), "2027-01-01T03:30:00+05:30");
  assert.equal(istWhen("2026-12-18T03:30:00+05:30"), "03:30 IST on 18 Dec 2026");
});

// --- the keychain ----------------------------------------------------------------------------------

test("the vault keeps only sealed bytes, in a private directory, and refuses a keychain it cannot trust", () => {
  const dir = join(tempDir("vault"), "credentials");
  const vault = new Vault(dir, fakeSeal(), "darwin");
  assert.equal(vault.problem(), null);
  vault.write("upstox-session", JSON.stringify({ accessToken: TOKEN }));
  const [file] = readdirSync(dir);
  assert.ok(!readFileSync(join(dir, file)).toString("latin1").includes(TOKEN), "sealed on disk");
  if (process.platform !== "win32") {
    assert.equal(statSync(dir).mode & 0o777, 0o700);
    assert.equal(statSync(join(dir, file)).mode & 0o777, 0o600);
  }
  assert.equal(JSON.parse(vault.read("upstox-session")).accessToken, TOKEN);
  vault.remove("upstox-session");
  assert.equal(vault.read("upstox-session"), null);

  const none = new Vault(dir, fakeSeal({ isEncryptionAvailable: () => false }), "darwin");
  assert.match(none.problem(), /keychain is not available/);
  assert.throws(() => none.write("upstox-keys", "x"));
  const plain = new Vault(dir, fakeSeal({ getSelectedStorageBackend: () => "basic_text" }), "linux");
  assert.match(plain.problem(), /no keyring/);
  assert.throws(() => plain.write("upstox-keys", "x"));
});

test("a sealed file this keychain cannot open is dropped, not trusted", () => {
  const dir = join(tempDir("vault"), "credentials");
  new Vault(dir, fakeSeal(), "darwin").write("upstox-keys", "{}");
  const other = new Vault(dir, fakeSeal({ decryptString: () => { throw new Error("wrong key"); } }), "darwin");
  assert.equal(other.read("upstox-keys"), null);
  assert.equal(existsSync(join(dir, "upstox-keys.sealed")), false);
});

// --- the flow ----------------------------------------------------------------------------------------

test("sign-in: the browser opens Upstox, the redirect's code is exchanged, the profile is read once, the token is sealed", async () => {
  const t = await setup();
  assert.equal(t.handlers[CHANNELS.upstoxState]().keys, "none");
  const saved = t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
  assert.equal(saved.ok, true);
  assert.equal(saved.data.keys, "keychain");
  assert.equal(saved.data.redirectUri, t.redirectUri);

  const started = await t.handlers[CHANNELS.upstoxSignIn]();
  assert.equal(started.phase, "waiting");
  assert.equal(t.opened.length, 1);
  assert.ok(t.opened[0].startsWith("https://api.upstox.com/v2/login/authorization/dialog?"));
  assert.equal(t.upstox.calls.length, 0, "nothing is called before the browser comes back");

  const page = await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
  assert.equal(page.status, 200);
  assert.match(page.text, /Signed in as Asha Rao/);
  assert.doesNotMatch(page.text, /<script/i);

  const state = t.handlers[CHANNELS.upstoxState]();
  assert.equal(state.phase, "signed_in");
  assert.deepEqual(state.account, { userId: "AB1234", userName: "Asha Rao" });
  assert.equal(state.expiresAt, "2026-12-18T03:30:00+05:30");
  assert.equal(state.error, null);

  // Exactly two calls to Upstox: the exchange and the one profile read.
  assert.deepEqual(t.upstox.calls.map((c) => `${c.init.method} ${c.url}`), [
    "POST https://api.upstox.com/v2/login/authorization/token",
    "GET https://api.upstox.com/v2/user/profile",
  ]);
  assert.deepEqual(Object.fromEntries(new URLSearchParams(t.upstox.calls[0].init.body)), {
    code: CODE,
    client_id: CLIENT_ID,
    client_secret: CLIENT_SECRET,
    redirect_uri: t.redirectUri,
    grant_type: "authorization_code",
  });
  assert.equal(t.upstox.calls[1].init.headers.Authorization, `Bearer ${TOKEN}`);

  // The token is in the keychain, sealed, and nowhere in plain text.
  const sealed = readdirSync(t.dir).map((f) => readFileSync(join(t.dir, f)).toString("latin1")).join("\n");
  for (const s of SECRETS) assert.ok(!sealed.includes(s), "sealed on disk");
  assert.equal(JSON.parse(new Vault(t.dir, fakeSeal(), "darwin").read("upstox-session")).accessToken, TOKEN);

  // Reading the state again calls nothing.
  t.handlers[CHANNELS.upstoxState]();
  assert.equal(t.upstox.calls.length, 2);
  // The listener is gone once the sign-in is over.
  await assert.rejects(redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) }));
});

test("a redirect without this sign-in's state is refused, and the real one still lands", async () => {
  const t = await setup();
  t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
  await t.handlers[CHANNELS.upstoxSignIn]();
  for (const params of [{ code: CODE }, { code: CODE, state: "forged" }, { code: CODE, state: stateOf(t.opened[0]).slice(0, -2) }]) {
    const page = await redirectBack(t.redirectUri, params);
    assert.equal(page.status, 400);
    assert.match(page.text, /not started by TipCheck/);
  }
  assert.equal(t.upstox.calls.length, 0, "no exchange for a forged redirect");
  assert.equal(t.handlers[CHANNELS.upstoxState]().phase, "waiting");
  const other = await fetch(`${t.redirectUri.replace("/upstox/callback", "/elsewhere")}?state=x`);
  assert.equal(other.status, 404);
  const page = await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
  assert.equal(page.status, 200);
  assert.equal(t.handlers[CHANNELS.upstoxState]().phase, "signed_in");
});

test("a declined sign-in, a refused exchange and a mismatched profile each end signed out, in words", async (tt) => {
  await tt.test("declined at Upstox", async () => {
    const t = await setup();
    t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
    await t.handlers[CHANNELS.upstoxSignIn]();
    const page = await redirectBack(t.redirectUri, { error: "access_denied", state: stateOf(t.opened[0]) });
    assert.equal(page.status, 400);
    const s = t.handlers[CHANNELS.upstoxState]();
    assert.equal(s.phase, "signed_out");
    assert.match(s.error, /declined or cancelled/);
    assert.equal(t.upstox.calls.length, 0);
  });
  await tt.test("exchange refused", async () => {
    const t = await setup({
      upstox: fakeUpstox({ exchange: () => ({ status: 401, json: async () => ({ status: "error", errors: [{ errorCode: "UDAPI100016", message: `Invalid ${CLIENT_SECRET}` }] }) }) }),
    });
    t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
    await t.handlers[CHANNELS.upstoxSignIn]();
    const page = await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
    assert.equal(page.status, 502);
    const s = t.handlers[CHANNELS.upstoxState]();
    assert.equal(s.phase, "signed_out");
    assert.equal(s.error, "Upstox refused the sign-in (401, UDAPI100016).");
    assertNoSecrets([s, t.pushed], "the state");
    assert.equal(t.upstox.calls.length, 1, "no profile read after a refused exchange");
    assert.equal(existsSync(join(t.dir, "upstox-session.sealed")), false);
  });
  await tt.test("profile names another user", async () => {
    const t = await setup({
      upstox: fakeUpstox({ profile: () => ({ status: 200, json: async () => ({ status: "success", data: { user_id: "ZZ9999", user_name: "Someone" } }) }) }),
    });
    t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
    await t.handlers[CHANNELS.upstoxSignIn]();
    await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
    const s = t.handlers[CHANNELS.upstoxState]();
    assert.equal(s.phase, "signed_out");
    assert.match(s.error, /different user/);
    assert.equal(existsSync(join(t.dir, "upstox-session.sealed")), false, "no token kept");
  });
  await tt.test("Upstox unreachable", async () => {
    const t = await setup({ upstox: fakeUpstox({ exchange: () => Promise.reject(new TypeError("fetch failed")) }) });
    t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
    await t.handlers[CHANNELS.upstoxSignIn]();
    await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
    assert.equal(t.handlers[CHANNELS.upstoxState]().error, "Upstox did not answer the sign-in (TypeError).");
  });
});

test("a sign-in nobody finishes lapses, and cancel stops listening", async () => {
  const t = await setup({ loginTimeoutMs: 150 });
  t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
  await t.handlers[CHANNELS.upstoxSignIn]();
  await waitFor(() => t.handlers[CHANNELS.upstoxState]().phase === "signed_out", 3000, "the lapse");
  assert.match(t.handlers[CHANNELS.upstoxState]().error, /not finished within five minutes/);
  await assert.rejects(redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) }));

  await t.handlers[CHANNELS.upstoxSignIn]();
  const cancelled = await t.handlers[CHANNELS.upstoxCancel]();
  assert.equal(cancelled.phase, "signed_out");
  await assert.rejects(redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[1]) }));
  assert.equal(t.upstox.calls.length, 0);
});

test("a port already taken is said in words, not thrown", async () => {
  const t = await setup();
  const blocker = createServer();
  await new Promise((r) => blocker.listen(t.port, "127.0.0.1", r));
  try {
    t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
    const s = await t.handlers[CHANNELS.upstoxSignIn]();
    assert.equal(s.phase, "signed_out");
    assert.match(s.error, new RegExp(`port ${t.port} is already in use`));
    assert.equal(t.opened.length, 0, "the browser is not opened when nothing could listen");
  } finally {
    await new Promise((r) => blocker.close(r));
  }
});

test("the session survives a restart, ends at 03:30 IST and then asks for a new sign-in", async () => {
  const t = await setup();
  await signedIn(t);
  // A new start of the app reads the same keychain.
  const again = new UpstoxSession({ vault: new Vault(t.dir, fakeSeal(), "darwin"), fetch: t.upstox.fetch, openExternal: async () => {}, env: {}, now: () => t.now.t });
  sessions.push(again);
  assert.equal(again.state().phase, "signed_in");
  assert.equal(t.upstox.calls.length, 2, "a restart makes no call");

  t.now.t = Date.parse("2026-12-18T03:29:59+05:30");
  assert.equal(again.state().phase, "signed_in");
  t.now.t = Date.parse("2026-12-18T03:30:00+05:30");
  const ended = again.state();
  assert.equal(ended.phase, "signed_out");
  assert.equal(ended.account, null);
  assert.equal(ended.expiresAt, null);
  assert.equal(ended.endedAt, "2026-12-18T03:30:00+05:30");
  assert.equal(existsSync(join(t.dir, "upstox-session.sealed")), false, "the dead token is removed");
  assert.equal(existsSync(join(t.dir, "upstox-keys.sealed")), true, "the keys stay");
});

test("sign-out removes the token; removing the keys signs out too", async () => {
  const t = await setup();
  await signedIn(t);
  const out = t.handlers[CHANNELS.upstoxSignOut]();
  assert.equal(out.phase, "signed_out");
  assert.equal(out.endedAt, null);
  assert.equal(existsSync(join(t.dir, "upstox-session.sealed")), false);

  t.now.t += 1;
  await t.handlers[CHANNELS.upstoxSignIn]();
  await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[1]) });
  assert.equal(t.handlers[CHANNELS.upstoxState]().phase, "signed_in");
  const forgot = await t.handlers[CHANNELS.upstoxForgetKeys]();
  assert.equal(forgot.keys, "none");
  assert.equal(forgot.phase, "signed_out");
  assert.deepEqual(readdirSync(t.dir), []);
});

test("keys from the environment (a development run) are used, cannot be replaced, and never reach the sidecar", async () => {
  const env = { TIPCHECK_UPSTOX_CLIENT_ID: CLIENT_ID, TIPCHECK_UPSTOX_CLIENT_SECRET: CLIENT_SECRET };
  const t = await setup({ env });
  env.TIPCHECK_UPSTOX_REDIRECT_URI = t.redirectUri;
  const s = t.handlers[CHANNELS.upstoxState]();
  assert.equal(s.keys, "environment");
  assert.equal(s.redirectUri, t.redirectUri);
  const refused = t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: "other", clientSecret: "other", redirectUri: t.redirectUri });
  assert.equal(refused.ok, false);
  await t.handlers[CHANNELS.upstoxSignIn]();
  assert.equal(new URL(t.opened[0]).searchParams.get("client_id"), CLIENT_ID);

  const sidecar = sidecarEnv({ PATH: "/bin", ...env, tipcheck_upstox_client_secret: CLIENT_SECRET }, "t".repeat(64));
  assertNoSecrets(sidecar, "the sidecar's environment");
  assert.equal(sidecar.PATH, "/bin");
});

test("a packaged app ignores keys in the environment and uses the ones the user saved", async () => {
  const env = {
    TIPCHECK_UPSTOX_CLIENT_ID: "env-key",
    TIPCHECK_UPSTOX_CLIENT_SECRET: "env-secret",
    TIPCHECK_UPSTOX_REDIRECT_URI: "http://127.0.0.1:5999/env",
  };
  const t = await setup({ env, packaged: true });
  const before = t.handlers[CHANNELS.upstoxState]();
  assert.equal(before.keys, "none");
  assert.equal(before.redirectUri, oauth.DEFAULT_REDIRECT_URI);
  await signedIn(t);
  assert.equal(t.handlers[CHANNELS.upstoxState]().keys, "keychain");
  const sent = new URL(t.opened[0]).searchParams;
  assert.equal(sent.get("client_id"), CLIENT_ID);
  assert.equal(sent.get("redirect_uri"), t.redirectUri);
  assert.equal(new URLSearchParams(t.upstox.calls[0].init.body).get("client_secret"), CLIENT_SECRET);
});

test("a redirect URL with no path is kept, shown and sent as entered, with no slash added", async () => {
  const t = await setup();
  const entered = `http://127.0.0.1:${t.port}`;
  await signedIn({ ...t, redirectUri: entered });
  assert.equal(t.handlers[CHANNELS.upstoxState]().redirectUri, entered);
  assert.equal(new URL(t.opened[0]).searchParams.get("redirect_uri"), entered);
  assert.equal(new URLSearchParams(t.upstox.calls[0].init.body).get("redirect_uri"), entered);
});

test("a keychain TipCheck cannot use turns sign-in off, in words, and nothing is written", async () => {
  const t = await setup({ seal: fakeSeal({ getSelectedStorageBackend: () => "basic_text" }), platform: "linux" });
  const s = t.handlers[CHANNELS.upstoxState]();
  assert.match(s.keychainProblem, /no keyring/);
  const refused = t.handlers[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri });
  assert.deepEqual([refused.ok, refused.error], [false, "no_keychain"]);
  assert.equal(existsSync(t.dir), false);
});

test("the IPC surface: no answer and no push the renderer gets carries a key, the code or the token", async () => {
  const t = await setup();
  const seen = [];
  const h = t.handlers;
  seen.push(h[CHANNELS.upstoxState]());
  seen.push(h[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: "bad secret", redirectUri: t.redirectUri }));
  seen.push(h[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: "https://x.example/cb" }));
  seen.push(h[CHANNELS.upstoxSaveKeys]({ clientId: CLIENT_ID, clientSecret: CLIENT_SECRET, redirectUri: t.redirectUri }));
  seen.push(await h[CHANNELS.upstoxSignIn]());
  await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
  seen.push(h[CHANNELS.upstoxState]());
  seen.push(h[CHANNELS.upstoxSignOut]());
  seen.push(await h[CHANNELS.upstoxCancel]());
  seen.push(await h[CHANNELS.upstoxForgetKeys]());
  assert.equal(seen[5].phase, "signed_in", "the flow did sign in");
  assertNoSecrets(seen, "an answer");
  assertNoSecrets(t.pushed, "a pushed state");
  // The renderer's surface is exactly these channels; each answers a state or a refusal.
  assert.deepEqual(Object.keys(h).sort(), [
    CHANNELS.upstoxCancel,
    CHANNELS.upstoxForgetKeys,
    CHANNELS.upstoxSaveKeys,
    CHANNELS.upstoxSignIn,
    CHANNELS.upstoxSignOut,
    CHANNELS.upstoxState,
  ].sort());
  const keys = new Set(["keys", "keychainProblem", "redirectUri", "phase", "account", "expiresAt", "endedAt", "error"]);
  for (const s of [...seen, ...t.pushed]) {
    const state = "ok" in s ? (s.ok ? s.data : null) : s;
    if (state) assert.deepEqual(new Set(Object.keys(state)), keys);
  }
});

// --- the screen --------------------------------------------------------------------------------------

function mountScreen(t) {
  const html = readFileSync(join(ROOT, "src", "renderer", "index.html"), "utf8");
  const dom = new JSDOM(html);
  dom.window.fetch = () => {
    throw new Error("the renderer must not fetch");
  };
  const listeners = [];
  const h = t.handlers;
  const bridge = {
    state: async () => h[CHANNELS.upstoxState](),
    onState: (fn) => listeners.push(fn),
    saveKeys: async (k) => h[CHANNELS.upstoxSaveKeys](k),
    forgetKeys: () => h[CHANNELS.upstoxForgetKeys](),
    signIn: () => h[CHANNELS.upstoxSignIn](),
    cancel: () => h[CHANNELS.upstoxCancel](),
    signOut: async () => h[CHANNELS.upstoxSignOut](),
  };
  const ui = mountSignIn(dom.window.document, bridge);
  const push = () => listeners.forEach((fn) => fn(h[CHANNELS.upstoxState]()));
  const $ = (sel) => dom.window.document.querySelector(sel);
  const click = (text) => {
    const b = [...dom.window.document.querySelectorAll("#upstox button, #upstox-keys button")].find((x) => x.textContent === text);
    assert.ok(b, `a "${text}" button`);
    b.click();
  };
  return { dom, ui, push, $, click };
}

test("the screen: add keys, sign in, see who and until when, sign out - and never a secret in the page", async () => {
  const t = await setup();
  const s = mountScreen(t);
  await s.ui.idle();
  assert.equal(s.$("#upstox .who").textContent, "Upstox: add your Upstox app's keys to sign in.");

  s.click("Upstox keys");
  assert.equal(s.$("#upstox-keys").hidden, false);
  assert.equal(s.$("#upstox-keys input[name=redirectUri]").value, oauth.DEFAULT_REDIRECT_URI);
  assert.equal(s.$("#upstox-keys input[name=clientSecret]").type, "password");
  s.$("#upstox-keys input[name=clientId]").value = CLIENT_ID;
  s.$("#upstox-keys input[name=clientSecret]").value = "has a space";
  s.$("#upstox-keys input[name=redirectUri]").value = t.redirectUri;
  s.$("#upstox-keys form").dispatchEvent(new s.dom.window.Event("submit", { cancelable: true }));
  await s.ui.idle();
  assert.match(s.$("#upstox-keys .error").textContent, /^Not saved: the API secret/);
  assert.equal(s.$("#upstox-keys input[name=clientSecret]").value, "", "the secret field is cleared either way");

  s.$("#upstox-keys input[name=clientSecret]").value = CLIENT_SECRET;
  s.$("#upstox-keys form").dispatchEvent(new s.dom.window.Event("submit", { cancelable: true }));
  await s.ui.idle();
  assert.equal(s.$("#upstox-keys").hidden, true);
  assert.equal(s.$("#upstox .who").textContent, "Upstox: not signed in.");

  s.click("Sign in to Upstox");
  await s.ui.idle();
  assert.equal(s.$("#upstox .who").textContent, "Finish signing in to Upstox in your browser…");
  assert.ok(s.$("#upstox").classList.contains("warn"));
  await redirectBack(t.redirectUri, { code: CODE, state: stateOf(t.opened[0]) });
  s.push();
  assert.equal(s.$("#upstox .who").textContent, "Upstox: Asha Rao (AB1234), signed in until 03:30 IST on 18 Dec 2026");
  assert.ok(s.$("#upstox").classList.contains("ok"));
  assertNoSecrets(s.dom.serialize(), "the page");

  t.now.t = Date.parse("2026-12-18T04:00:00+05:30");
  s.push();
  assert.equal(s.$("#upstox .who").textContent, "Your Upstox session ended at 03:30 IST on 18 Dec 2026. Sign in again.");
  s.click("Sign in to Upstox");
  await s.ui.idle();
  s.click("Cancel");
  await s.ui.idle();
  assert.equal(s.$("#upstox .who").textContent, "Upstox: not signed in.");
  assertNoSecrets(s.dom.serialize(), "the page");
});

test("the keys panel is drawn only while it is open: not at launch, nor after Close or a save", async () => {
  const t = await setup();
  const s = mountScreen(t);
  await s.ui.idle();
  // The page's own stylesheet decides this, so ask for the computed display, not the attribute. In a
  // browser every page rule beats the browser's own [hidden] rule; jsdom compares the two by
  // specificity alone. Raising every page rule by one id gives the browser's order back and leaves
  // the page's rules in the same order among themselves.
  for (const sheet of s.dom.window.document.styleSheets) {
    for (const rule of sheet.cssRules) {
      if (rule.selectorText) rule.selectorText = rule.selectorText.split(",").map((x) => `${x}:not(#none)`).join(",");
    }
  }
  const display = () => s.dom.window.getComputedStyle(s.$("#upstox-keys")).display;
  assert.equal(display(), "none", "at launch");

  s.click("Upstox keys");
  assert.equal(display(), "flex", "opened");
  s.click("Close");
  assert.equal(display(), "none", "after Close");

  s.click("Upstox keys");
  s.$("#upstox-keys input[name=clientId]").value = CLIENT_ID;
  s.$("#upstox-keys input[name=clientSecret]").value = CLIENT_SECRET;
  s.$("#upstox-keys input[name=redirectUri]").value = t.redirectUri;
  s.$("#upstox-keys form").dispatchEvent(new s.dom.window.Event("submit", { cancelable: true }));
  await s.ui.idle();
  assert.equal(display(), "none", "after a save");
});
