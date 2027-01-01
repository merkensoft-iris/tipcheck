// "Run the checks" for the chosen company: the eight checks in the report's order, one row each.
// A check the app runs has a row that follows it while it runs (what it is doing, in words) and then
// says how it ended - done, partial or could not run - and why; the rest say that the app does not
// run them yet, so their card shows the stored answers. There is no overall result: each row is its
// own check, and the report below is where each one's finding is.
//
// The page asks main to start the run and is answered at once; it then reads how far it has got once
// a second until the run ends, and has the report read again.

import type { AppState, Bridge, CardId, CheckProgress, CheckStep, ChecksView, Company, Run } from "../shared/api.js";
import { date, statusWords } from "./format.js";

type El = <K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string) => HTMLElementTagNameMap[K];

export interface ChecksHooks {
  el: El;
  track<T>(work: Promise<T>): Promise<T>;
  /** Read the company's report and what is held again, if it is still the one on screen. */
  reload(companyId: number): void;
  titles: Record<CardId, string>;
  runLine(run: Run): string;
  /** The checks the app runs, once they are read. */
  registered(checkIds: string[]): void;
}

export interface Checks {
  /** Draw the screen for a company, or nothing at all. */
  show(company: Company | null): void;
  /** The engine's state changed: a run needs it running and its store ready. */
  setApp(state: AppState): void;
}

/** How often a running check is asked how far it has got. */
export const FOLLOW_MS = 1000;

type Mark = "ok" | "part" | "run" | "q" | "no";
const MARKS: Record<Mark, string> = { ok: "✓", part: "!", run: "", q: "", no: "×" };

const STATE_WORDS: Record<CheckStep["state"], string> = {
  waiting: "waiting",
  running: "running",
  done: "done",
  partial: "partial",
  cant_run: "could not run",
  failed: "failed",
};

const STATE_MARK: Record<CheckStep["state"], Mark> = {
  waiting: "q",
  running: "run",
  done: "ok",
  partial: "part",
  cant_run: "no",
  failed: "no",
};

/** Checks that only read prices already held on this computer and fetch nothing. */
const READS_HELD_PRICES: ReadonlySet<CardId> = new Set(["price_reaction", "breakouts", "vs_market"]);
/** Checks that fetch the filings and price them on the day prices already held on this computer. */
const READS_FILINGS_AND_PRICES: ReadonlySet<CardId> = new Set(["valuation"]);

/** What the app's run of a check reads, in words, and what "the same" input is when nothing is new. */
function reads(card: CardId): { does: string; same: string } {
  if (READS_HELD_PRICES.has(card)) return { does: "it reads the day prices held on this computer, and fetches nothing.", same: "prices" };
  if (READS_FILINGS_AND_PRICES.has(card)) {
    return { does: "it fetches what is missing from NSE's archive, reads the filings since 2018, and prices them on the day prices held on this computer; it fetches no prices.", same: "filings and prices" };
  }
  return { does: "it fetches what is missing from NSE's archive and reads the filings since 2018.", same: "filings" };
}

export function mountChecks(doc: Document, bridge: Bridge, { el, track, reload, titles, runLine, registered }: ChecksHooks): Checks {
  const box = doc.getElementById("checks") as HTMLElement;
  let company: Company | null = null;
  let app: AppState | null = null;
  let view: ChecksView | null = null;
  let error: string | null = null;
  let seq = 0;
  let following: { timer: ReturnType<typeof setTimeout>; release: () => void } | null = null;

  const engine = () => app?.sidecar === "running" && app.store?.state === "ready";

  async function read(companyId: number): Promise<void> {
    const mine = ++seq;
    const answer = await track(bridge.checks(companyId));
    if (mine !== seq || company?.company_id !== companyId) return;
    const wasRunning = view?.progress?.running ?? false;
    if (answer.ok) {
      view = answer.data;
      error = null;
      registered(view.registered.map((c) => c.check_id));
    } else {
      error = `Could not read the checks: ${statusWords(answer.error, answer.reason)}`;
    }
    render();
    if (view?.progress?.running) follow(companyId);
    else if (wasRunning) reload(companyId);
  }

  function follow(companyId: number): void {
    stopFollowing();
    // A pending read counts as work until it is asked, so `idle()` waits for the run to end.
    let release: () => void = () => {};
    void track(new Promise<void>((resolve) => (release = resolve)));
    const timer = setTimeout(() => {
      following = null;
      void read(companyId).finally(release);
    }, FOLLOW_MS);
    following = { timer, release };
  }

  function stopFollowing(): void {
    if (!following) return;
    clearTimeout(following.timer);
    following.release();
    following = null;
  }

  async function run(companyId: number): Promise<void> {
    if (view?.progress?.running) return;
    const answer = await track(bridge.runChecks(companyId));
    if (company?.company_id !== companyId) return;
    if (!answer.ok) {
      error = answer.error === "checks_running" ? `The checks are already running${answer.reason ? ` (${answer.reason})` : ""}.` : `Could not start the checks: ${statusWords(answer.error, answer.reason)}`;
      render();
      return;
    }
    if (view) view = { ...view, progress: answer.data.progress };
    render();
    follow(companyId);
  }

  function render(): void {
    box.hidden = company === null;
    if (!company) return;
    const head = el("div", "pull-top");
    const title = el("div");
    title.append(el("div", "label", "Run the checks for"), el("h2", "", company.display_name));
    head.append(title);
    box.replaceChildren(head);
    box.append(el("p", "note", "The same checks in the same order for every company. Each ends done, partial (it ran, but something is missing) or could not run, and says which and why. There is no overall score: each check is its own."));
    if (error) box.append(el("p", "na", error));
    if (!view) {
      box.append(el("p", "muted", "Reading the checks…"));
      return;
    }
    const steps = el("div", "steps");
    const progress = view.progress;
    const runs = new Map(view.registered.map((c) => [c.check_id, c]));
    view.cards.forEach((card, i) => {
      const step = progress?.steps.find((s) => s.check_id === card);
      steps.append(runs.has(card) ? ranRow(card, i + 1, step, view!.latest_runs[card]) : storedRow(card, i + 1, view!.latest_runs[card]));
    });
    box.append(steps, foot(progress));
  }

  function row(card: CardId, n: number, mark: Mark, stands: string, said: HTMLElement[]): HTMLElement {
    const line = el("div", `stp${mark === "part" || mark === "no" ? " amber" : ""}`);
    line.dataset.check = card;
    const words = el("div");
    words.append(el("b", "", `${n} · ${titles[card]}`), ...said);
    const icon = el("span", `ico ${mark === "no" ? "part" : mark}`, MARKS[mark]);
    icon.setAttribute("aria-hidden", "true");
    line.append(icon, words, el("div", "s", stands));
    return line;
  }

  function ranRow(card: CardId, n: number, step: CheckStep | undefined, latest: Run | undefined): HTMLElement {
    if (!step) {
      const said = [el("div", "d", `The app runs this check: ${reads(card).does}`)];
      said.push(el("div", "d", latest ? `Latest run: ${runLine(latest)}` : "Not run for this company yet."));
      return row(card, n, "q", latest?.origin === "app" ? "ready to run again" : "not run in the app yet", said);
    }
    const said: HTMLElement[] = [];
    if (step.state === "running") {
      const doing = el("div", "d", step.doing ?? "starting…");
      doing.setAttribute("role", "status");
      said.push(doing);
    } else if (step.state === "waiting") {
      said.push(el("div", "d", "Waiting for the check before it."));
    } else {
      const outcome = el("div", `d outcome${step.state === "failed" ? " bad" : ""}`, step.said ?? "");
      outcome.setAttribute("role", "status");
      said.push(outcome);
      if (step.reason && step.state !== "done") said.push(el("div", "d na", `Why: ${step.reason}`));
      said.push(el("div", "d", step.run_id === null
        ? `Nothing new to write: the stored answers are already this version's, for the same ${reads(card).same}.`
        : `Wrote run ${step.run_id}: added ${step.added}, overwrote ${step.overwritten}, kept ${step.kept} earlier answer${step.kept === 1 ? "" : "s"} in the history.`));
    }
    return row(card, n, STATE_MARK[step.state], `${STATE_WORDS[step.state]} · version ${step.version}`, said);
  }

  function storedRow(card: CardId, n: number, latest: Run | undefined): HTMLElement {
    const said = [el("div", "d", "The app does not run this check yet: its card shows the answers stored in this copy.")];
    if (latest) said.push(el("div", "d", `Latest: ${runLine(latest)}`));
    else said.push(el("div", "d na", "No stored answer for this company."));
    return row(card, n, latest ? "ok" : "no", latest ? "stored answers" : "nothing stored", said);
  }

  function foot(progress: CheckProgress | null): HTMLElement {
    const line = el("div", "pull-foot");
    const running = progress?.running ?? false;
    const button = el("button", "primary", running ? "Running…" : progress ? "Run the checks again" : "Run the checks");
    button.type = "button";
    button.disabled = running || !engine() || view === null;
    button.addEventListener("click", () => company && void run(company.company_id));
    const words = running
      ? `Started ${date(progress!.started_at)}. You can read the report meanwhile; it is read again when the run ends.`
      : progress?.finished_at
        ? `Last run in this window ended ${progress.finished_at.slice(11, 16)} IST on ${date(progress.finished_at)}.`
        : engine() ? "Filings are fetched from NSE's public archive only, one every 1.5 s or more, and not during 08:00–16:30 IST on a weekday." : "Waiting for the store…";
    line.append(button, el("span", "note", words));
    return line;
  }

  return {
    show(next) {
      stopFollowing();
      company = next;
      view = null;
      error = null;
      render();
      if (next && engine()) void read(next.company_id);
    },
    setApp(state) {
      const was = engine();
      app = state;
      if (!was && engine() && company) void read(company.company_id);
      else render();
    },
  };
}
