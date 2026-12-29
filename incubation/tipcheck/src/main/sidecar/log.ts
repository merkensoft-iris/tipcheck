// The sidecar's log: every spawn, every line it printed, every status change and restart, appended to
// <userData>/logs/sidecar.log and kept in a ring the UI can replay. A crash loop keeps its history:
// the file is appended to, not rewritten per spawn, and rolled to sidecar.log.1 whenever it passes
// ROLL_BYTES, whether at start or during a long session.
// No line ever carries a secret - the sidecar's token and the Upstox token are both redacted on the
// way in, whatever printed them. A line reaches here whole: the splitter in handshake.ts joins one
// that arrived in chunks, so a token split across two of them is still found.

import { appendFileSync, existsSync, mkdirSync, renameSync, statSync } from "node:fs";
import { dirname } from "node:path";

export const RING_SIZE = 300;
export const ROLL_BYTES = 1024 * 1024;
/** Far more than one run has: a token per spawn, and one per Upstox sign-in. */
const SECRETS_KEPT = 64;

export class SidecarLog {
  private ring: string[] = [];
  private secrets: string[] = [];
  private size = 0;

  constructor(
    private readonly file: string | null,
    private readonly now: () => Date = () => new Date(),
    private readonly listener: ((line: string) => void) | null = null,
  ) {
    if (file) {
      mkdirSync(dirname(file), { recursive: true });
      this.size = existsSync(file) ? statSync(file).size : 0;
      this.rollIfFull();
    }
  }

  /**
   * A value that must never be written, from now on. Earlier ones stay hidden too: a sidecar being
   * replaced, or a pull begun before a new sign-in, can still print the token it was given.
   */
  redact(secret: string): void {
    if (secret) this.secrets = [...this.secrets.filter((s) => s !== secret), secret].slice(-SECRETS_KEPT);
  }

  /** `text` with every secret replaced, the longest first in case one contains another. */
  clean(text: string): string {
    const longestFirst = [...this.secrets].sort((a, b) => b.length - a.length);
    return longestFirst.reduce((left, secret) => left.split(secret).join("<token>"), text);
  }

  write(line: string): void {
    const text = this.clean(line);
    const stamped = `[${this.now().toISOString()}] ${text}`;
    this.ring.push(stamped);
    if (this.ring.length > RING_SIZE) this.ring.shift();
    if (this.file) {
      try {
        appendFileSync(this.file, stamped + "\n");
        this.size += Buffer.byteLength(stamped + "\n");
        this.rollIfFull();
      } catch {
        // A log that cannot be written must not take the sidecar down with it.
      }
    }
    this.listener?.(stamped);
  }

  lines(): string[] {
    return [...this.ring];
  }

  private rollIfFull(): void {
    if (!this.file || this.size <= ROLL_BYTES) return;
    renameSync(this.file, `${this.file}.1`);
    this.size = 0;
  }
}
