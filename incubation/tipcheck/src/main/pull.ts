// "Pull the data": the one place the Upstox sign-in meets the price refresh. It takes the access token
// from the session at the moment of each call, hands it to the sidecar in that one request's header,
// and answers the renderer with what happened. The renderer names a company and nothing else; the
// paths are built here from its checked id and the names the sidecar gives. The token is never kept, logged or put in an answer. No
// Electron import, so the tests drive it directly.

import type { Answer, BenchmarkPull, Held, PriceRefresh, Pulled, UpstoxState } from "../shared/api.js";
import { answerOf, isId, refused, type Sidecar } from "./bridge.js";
import { RefreshCut, RefreshTimedOut, SidecarUnavailable } from "./sidecar/manager.js";

/** The part of the UpstoxSession a pull needs. */
export interface SignIn {
  tokenForRefresh(): string | null;
  state(): UpstoxState;
}

/** The characters upstoxday sends a bearer token with. Any other could not be a header's value. */
const USABLE_TOKEN = /^[A-Za-z0-9._~+/=-]{1,4096}$/;

/**
 * One press brings the company's prices, then the Nifty fund's, then its sector index's, one after
 * another. The sidecar says which, and asks Upstox nothing for one that is already complete. The first
 * that fails ends it: nothing more is asked for, and what came before it stays.
 */
export function makePullHandler(sidecar: Sidecar, signIn: SignIn): (companyId: unknown) => Promise<Answer<Pulled>> {
  /** The token as it is at this moment: a session can end between two of the three. */
  function token(): { ok: true; token: string } | Failure {
    const held = signIn.tokenForRefresh();
    if (held === null) {
      const { endedAt } = signIn.state();
      return endedAt === null ? failed("signed_out") : failed("session_ended", endedAt);
    }
    return USABLE_TOKEN.test(held) ? { ok: true, token: held } : failed("upstox_token_unusable");
  }

  async function ask<T>(path: string, secret: string, refresh: boolean): Promise<Answer<T>> {
    try {
      const { status, body } = refresh ? await sidecar.request(path, { method: "POST", upstoxToken: secret }) : await sidecar.request(path);
      // The sidecar never repeats the token. If it ever did, the answer stops here.
      if (JSON.stringify(body ?? null).includes(secret)) return failed("internal");
      return answerOf<T>(status, body);
    } catch (err) {
      if (err instanceof SidecarUnavailable) return failed("sidecar_unavailable", err.message);
      if (err instanceof RefreshTimedOut) return failed("refresh_timed_out", err.message);
      if (err instanceof RefreshCut) return failed("refresh_cut");
      return failed("internal");
    }
  }

  async function refresh(path: string): Promise<Answer<PriceRefresh>> {
    const now = token();
    return now.ok ? ask<PriceRefresh>(path, now.token, true) : now;
  }

  return async (companyId) => {
    if (!isId(companyId)) return refused("not a company id");
    const now = token();
    if (!now.ok) return now;
    const held = await ask<Held>(`/companies/${companyId}/held`, now.token, false);
    if (!held.ok) return held;
    const company = await refresh(`/companies/${companyId}/prices/refresh`);
    if (!company.ok) return company;
    const benchmarks: BenchmarkPull[] = [];
    for (const { route, name } of held.data.pulls) {
      if (benchmarks.some((b) => b.state === "failed")) {
        benchmarks.push({ route, name, state: "not_asked" });
        continue;
      }
      const answer = await refresh(`/benchmarks/${route}/prices/refresh`);
      benchmarks.push(answer.ok ? { route, name, state: "came", result: answer.data } : { route, name, state: "failed", error: answer.error, reason: answer.reason });
    }
    return { ok: true, data: { ...company.data, benchmarks } };
  };
}

type Failure = { ok: false; error: string; reason: string | null };

function failed(error: string, reason: string | null = null): Failure {
  return { ok: false, error, reason };
}
