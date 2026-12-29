// "Pull the data": the one place the Upstox sign-in meets the price refresh. It takes the access token
// from the session at the moment of the call, hands it to the sidecar in that one request's header,
// and answers the renderer with what happened. The renderer names a company and nothing else; the
// path is built here from its checked id. The token is never kept, logged or put in an answer. No
// Electron import, so the tests drive it directly.

import type { Answer, PriceRefresh, UpstoxState } from "../shared/api.js";
import { answerOf, isId, refused, type Sidecar } from "./bridge.js";
import { RefreshCut, RefreshTimedOut, SidecarUnavailable } from "./sidecar/manager.js";

/** The part of the UpstoxSession a pull needs. */
export interface SignIn {
  tokenForRefresh(): string | null;
  state(): UpstoxState;
}

/** The characters upstoxday sends a bearer token with. Any other could not be a header's value. */
const USABLE_TOKEN = /^[A-Za-z0-9._~+/=-]{1,4096}$/;

export function makePullHandler(sidecar: Sidecar, signIn: SignIn): (companyId: unknown) => Promise<Answer<PriceRefresh>> {
  return async (companyId) => {
    if (!isId(companyId)) return refused("not a company id");
    const token = signIn.tokenForRefresh();
    if (token === null) {
      const { endedAt } = signIn.state();
      return endedAt === null ? failed("signed_out") : failed("session_ended", endedAt);
    }
    if (!USABLE_TOKEN.test(token)) return failed("upstox_token_unusable");
    try {
      const { status, body } = await sidecar.request(`/companies/${companyId}/prices/refresh`, { method: "POST", upstoxToken: token });
      // The sidecar never repeats the token. If it ever did, the answer stops here.
      if (JSON.stringify(body ?? null).includes(token)) return failed("internal");
      return answerOf<PriceRefresh>(status, body);
    } catch (err) {
      if (err instanceof SidecarUnavailable) return failed("sidecar_unavailable", err.message);
      if (err instanceof RefreshTimedOut) return failed("refresh_timed_out", err.message);
      if (err instanceof RefreshCut) return failed("refresh_cut");
      return failed("internal");
    }
  };
}

function failed(error: string, reason: string | null = null): Answer<PriceRefresh> {
  return { ok: false, error, reason };
}
