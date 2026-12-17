// The Upstox sign-in on the screen: an indicator at the top right (signed in as whom and until when,
// waiting for the browser, or signed out), its one action, and the panel where the user gives
// TipCheck their own Upstox app's keys. Everything goes through `window.tipcheck.upstox`; main never
// sends a key or a token back, so this page could not show one if it tried. Every node is built with
// textContent, never innerHTML.

import type { UpstoxBridge, UpstoxState } from "../shared/api.js";
import { date } from "./format.js";

export interface SignIn {
  /** Resolves once no call to main is pending. */
  idle(): Promise<void>;
}

/** "2026-12-18T03:30:00+05:30" -> "03:30 IST on 18 Dec 2026". Main sends every time in IST. */
export function istWhen(iso: string | null): string {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}\+05:30$/.exec(iso ?? "");
  return m ? `${m[2]} IST on ${date(m[1])}` : "";
}

export function mountSignIn(doc: Document, upstox: UpstoxBridge): SignIn {
  const el = <K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string): HTMLElementTagNameMap[K] => {
    const node = doc.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const box = doc.getElementById("upstox") as HTMLElement;
  const panel = doc.getElementById("upstox-keys") as HTMLElement;

  let pending = 0;
  let waiters: (() => void)[] = [];
  const track = async <T>(work: Promise<T>): Promise<T> => {
    pending++;
    try {
      return await work;
    } finally {
      pending--;
      if (pending === 0) waiters.splice(0).forEach((fn) => fn());
    }
  };
  const idle = () => (pending === 0 ? Promise.resolve() : new Promise<void>((resolve) => waiters.push(resolve)));

  let state: UpstoxState | null = null;
  const call = (work: Promise<UpstoxState>) => void track(work.then(render));
  const button = (text: string, action: () => void, cls = "") => {
    const b = el("button", cls, text);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
  };

  // --- the indicator -----------------------------------------------------------------------------

  function render(next: UpstoxState): void {
    state = next;
    box.replaceChildren();
    box.className = "upstox";
    const line = el("span", "who");
    box.append(line);
    const keysButton = () => button("Upstox keys", () => togglePanel(), "quiet");
    if (next.phase === "signed_in" && next.account) {
      box.classList.add("ok");
      const who = next.account.userName ? `${next.account.userName} (${next.account.userId})` : next.account.userId;
      line.textContent = `Upstox: ${who}, signed in until ${istWhen(next.expiresAt)}`;
      box.append(button("Sign out", () => call(upstox.signOut())));
    } else if (next.phase === "waiting") {
      box.classList.add("warn");
      line.textContent = "Finish signing in to Upstox in your browser…";
      box.append(button("Cancel", () => call(upstox.cancel())));
    } else if (next.keychainProblem && next.keys !== "environment") {
      box.classList.add("bad");
      line.textContent = `Upstox sign-in is off: ${next.keychainProblem}.`;
    } else if (next.keys === "none") {
      line.textContent = "Upstox: add your Upstox app's keys to sign in.";
      box.append(keysButton());
    } else {
      if (next.endedAt) {
        box.classList.add("warn");
        line.textContent = `Your Upstox session ended at ${istWhen(next.endedAt)}. Sign in again.`;
      } else {
        line.textContent = "Upstox: not signed in.";
      }
      box.append(button("Sign in to Upstox", () => call(upstox.signIn()), "primary"), keysButton());
    }
    if (next.error) box.append(el("span", "error", next.error));
    if (!panel.hidden) renderPanel();
  }

  // --- the keys panel ----------------------------------------------------------------------------

  function togglePanel(): void {
    panel.hidden = !panel.hidden;
    if (!panel.hidden) renderPanel();
  }

  function renderPanel(): void {
    if (!state) return;
    const s = state;
    panel.replaceChildren();
    panel.append(el("h2", "", "Your Upstox app"));
    panel.append(
      el(
        "p",
        "note",
        "TipCheck signs in through your own Upstox developer app. Make one in Upstox's developer console and register this redirect URL on it exactly; then give TipCheck its API key and secret. They are kept in this computer's keychain and are never shown again.",
      ),
    );
    if (s.keys === "environment") {
      panel.append(el("p", "note", "This run takes the keys from the environment (TIPCHECK_UPSTOX_CLIENT_ID), so they cannot be changed here."));
      panel.append(button("Close", () => togglePanel(), "quiet"));
      return;
    }
    const form = el("form", "keys-form");
    const field = (label: string, name: string, type: string, value = "") => {
      const wrap = el("label", "field");
      wrap.append(el("span", "label", label));
      const input = el("input");
      input.name = name;
      input.type = type;
      input.value = value;
      input.autocomplete = "off";
      input.spellcheck = false;
      wrap.append(input);
      form.append(wrap);
      return input;
    };
    const id = field("API key", "clientId", "text");
    const secret = field("API secret", "clientSecret", "password");
    const redirect = field("Redirect URL", "redirectUri", "text", s.redirectUri);
    if (s.keys === "keychain") form.append(el("p", "note", "Keys are saved. Saving again replaces them."));
    const said = el("p", "error");
    const actions = el("div", "actions");
    const save = el("button", "primary", "Save keys");
    save.type = "submit";
    actions.append(save);
    if (s.keys === "keychain") {
      actions.append(button("Remove keys", () => call(upstox.forgetKeys().then((st) => ((panel.hidden = true), st))), "quiet"));
    }
    actions.append(button("Close", () => togglePanel(), "quiet"));
    form.append(actions, said);
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const keys = { clientId: id.value, clientSecret: secret.value, redirectUri: redirect.value };
      secret.value = "";
      const saved = upstox.saveKeys(keys).then((answer) => {
        if (answer.ok) {
          id.value = "";
          panel.hidden = true;
          render(answer.data);
        } else {
          said.textContent = `Not saved: ${answer.reason ?? answer.error}.`;
        }
      });
      void track(saved);
    });
    panel.append(form);
  }

  upstox.onState(render);
  void track(upstox.state().then(render));
  return { idle };
}
