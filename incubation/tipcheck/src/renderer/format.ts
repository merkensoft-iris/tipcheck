// How a stored value reads on screen. A value that is not there says which kind of not-there it is,
// in the store's closed status vocabulary (docs/store.md), with its reason - never 0, never blank.
// Money is stored in rupees and shown in crore with Indian grouping; dates as "30 Sep 2026".

import type { Measure } from "../shared/api.js";

/** What one cell shows: its text, and whether it is a gap (drawn amber, italic). */
export interface Shown {
  text: string;
  missing: boolean;
}

export const STATUS_WORDS: Record<string, string> = {
  ok: "ok",
  not_measured: "not measured",
  too_recent: "too recent",
  held_back: "held back",
  not_in_filing: "not in the filing",
  not_applicable: "not applicable",
  not_computed: "not computed",
  unavailable: "unavailable",
  before_price_history: "before price history",
};

export const NOT_RECORDED: Shown = { text: "not recorded", missing: true };

export function statusWords(status: string, reason: string | null): string {
  const words = STATUS_WORDS[status] ?? status.replace(/_/g, " ");
  return reason ? `${words}: ${reason}` : words;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-09-30" or an ISO time -> "30 Sep 2026" (the date as written, which is IST throughout). */
export function date(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  if (!m) return iso ?? "";
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
}

/** A quarter named by its months, as the Phase 1 screens do: "2026-09-30" -> "Jul–Sep 2026". */
export function quarter(periodEnd: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(periodEnd ?? "");
  if (!m) return periodEnd ?? "";
  const names: Record<string, string> = { "03-31": "Jan–Mar", "06-30": "Apr–Jun", "09-30": "Jul–Sep", "12-31": "Oct–Dec" };
  const name = names[`${m[2]}-${m[3]}`];
  return name ? `${name} ${m[1]}` : date(periodEnd);
}

/** A subject key in words: "release/2026-09-30/C" -> "Jul–Sep 2026, consolidated". */
export function subject(key: string): string {
  const [kind, when, basis] = key.split("/");
  if (kind === "release") return `${quarter(when)}${basis === "C" ? ", consolidated" : basis === "S" ? ", standalone" : ""}`;
  if (kind === "breakout") return `breakout of ${date(when)}`;
  if (kind === "shp") return `shareholding at ${date(when)}`;
  if (kind === "company") return "where it stood";
  return key;
}

const group = (v: number, digits: number) =>
  v.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Rupees in crore: 353600000 -> "₹35.4 cr", whole crore from ₹10,000 cr; a loss keeps its sign in front. */
export function crore(rupees: number): string {
  const cr = rupees / 1e7;
  return `${cr < 0 ? "−" : ""}₹${group(Math.abs(cr), Math.abs(cr) >= 10_000 ? 0 : 1)} cr`;
}

export function rupees(v: number): string {
  return `₹${group(v, 2)}`;
}

export function pct(v: number, { signed = true, digits = 1 } = {}): string {
  const sign = v > 0 && signed ? "+" : v < 0 ? "−" : "";
  return `${sign}${group(Math.abs(v), digits)}%`;
}

export function pts(v: number, digits = 1): string {
  const sign = v > 0 ? "+" : v < 0 ? "−" : "";
  return `${sign}${group(Math.abs(v), digits)} pts`;
}

export function ratio(v: number, digits = 2): string {
  return `${v < 0 ? "−" : ""}${group(Math.abs(v), digits)}`;
}

export type Kind = "crore" | "rupees" | "pct" | "pct_unsigned" | "pct2" | "pts" | "ratio1" | "ratio2" | "times" | "date" | "text";

function asKind(v: number, kind: Kind): string {
  switch (kind) {
    case "crore":
      return crore(v);
    case "rupees":
      return rupees(v);
    case "pct":
      return pct(v);
    case "pct_unsigned":
      return pct(v, { signed: false });
    case "pct2":
      return pct(v, { signed: false, digits: 2 });
    case "pts":
      return pts(v);
    case "ratio1":
      return ratio(v, 1);
    case "times":
      return `${ratio(v, 1)}×`;
    default:
      return ratio(v, 2);
  }
}

/** One stored measure as it reads: its value in `kind`, its text, or its status and reason. */
export function measure(m: Measure | undefined, kind: Kind = "text"): Shown {
  if (!m) return NOT_RECORDED;
  if (m.status !== "ok") return { text: statusWords(m.status, m.reason), missing: true };
  if (kind === "date" && m.text) return { text: date(m.text), missing: false };
  if (m.value !== null && kind !== "text") return { text: asKind(m.value, kind), missing: false };
  if (m.text !== null && m.text !== "") return { text: m.text, missing: false };
  if (m.value !== null) return { text: ratio(m.value), missing: false };
  return NOT_RECORDED;
}

/** A computed number that may be absent (a pledge share with no filing to read it from). */
export function maybe(v: number | null | undefined, kind: Kind): Shown {
  return v === null || v === undefined || Number.isNaN(v) ? NOT_RECORDED : { text: asKind(v, kind), missing: false };
}

export const ORIGIN_WORDS: Record<string, string> = {
  study_import: "imported from the study",
  recomputed: "recomputed",
  app: "run in the app",
};

export const RUN_STATUS_WORDS: Record<string, string> = {
  done: "done",
  partial: "partial",
  cant_run: "could not run",
  failed: "failed",
};

export const KEPT_WHY: Record<string, string> = {
  check_version: "a new version of the check",
  restatement: "a restated filing",
  ca_adjustment: "a split or bonus adjustment",
};
