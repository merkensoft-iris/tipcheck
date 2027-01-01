// "Export a check": the page hands over the finished file as text, and main writes it, only where the
// save dialog said. The page is told whether it was saved, never where: no path, and no error text
// that could quote one, goes back. No Electron import, so the tests drive it with a made-up dialog.

import type { Answer } from "../shared/api.js";
import { refused } from "./bridge.js";

/** Far more than a report is; a page that sends more has gone wrong. */
export const MAX_EXPORT = 8 * 1024 * 1024;

export interface ExportDeps {
  /** The system's save dialog, opened on this file name: the path chosen, or null when cancelled. */
  choose(name: string): Promise<string | null>;
  write(path: string, text: string): Promise<void>;
  /** `text` with every token main knows of taken out (SidecarLog.clean). The page never has one. */
  clean(text: string): string;
  now?(): Date;
}

/** A file name from a company's name: nothing in it can name a folder. */
export function fileName(company: string, now: Date): string {
  const safe = company.replace(/[^A-Za-z0-9&_-]+/g, " ").trim().slice(0, 40).trim();
  const ist = new Date(now.getTime() + 5.5 * 3_600_000).toISOString().slice(0, 10);
  return `TipCheck ${safe || "check"} ${ist}.html`;
}

const WHY: Record<string, string> = {
  ENOSPC: "the disk is full",
  EDQUOT: "the disk is full",
  EACCES: "TipCheck may not write in that folder",
  EPERM: "TipCheck may not write in that folder",
  EROFS: "that disk can only be read",
  ENOENT: "that folder is not there any more",
  EISDIR: "that name is a folder's",
  EBUSY: "another program has that file open",
};

export function makeExportHandler(deps: ExportDeps): (company: unknown, html: unknown) => Promise<Answer<{ saved: boolean }>> {
  let open = false;
  return async (company, html) => {
    if (typeof company !== "string" || typeof html !== "string") return refused("not a check to export");
    if (!html.startsWith("<!doctype html>") || html.length > MAX_EXPORT || /<script/i.test(html)) return refused("not a check to export");
    if (open) return refused("a save dialog is already open");
    open = true;
    try {
      const path = await deps.choose(fileName(company, deps.now?.() ?? new Date()));
      if (path === null) return { ok: true, data: { saved: false } };
      await deps.write(path, deps.clean(html));
      return { ok: true, data: { saved: true } };
    } catch (err) {
      const code = (err as NodeJS.ErrnoException | null)?.code;
      return { ok: false, error: "export_failed", reason: WHY[code ?? ""] ?? `the computer refused${code ? ` (${code})` : ""}` };
    } finally {
      open = false;
    }
  };
}
