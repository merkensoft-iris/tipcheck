// The sidecar's log: every spawn, every line it printed, every status change and restart, appended to
// <userData>/logs/sidecar.log and kept in a ring the UI can replay. A crash loop keeps its history:
// the file is appended to, not rewritten per spawn, and rolled to sidecar.log.1 whenever it passes
// ROLL_BYTES, whether at start or during a long session.
// No line ever carries the token - it is redacted on the way in, whatever printed it.

import { appendFileSync, existsSync, mkdirSync, renameSync, statSync } from "node:fs";
import { dirname } from "node:path";

export const RING_SIZE = 300;
export const ROLL_BYTES = 1024 * 1024;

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

  /** A value that must never be written: the current token. */
  redact(secret: string): void {
    if (secret) this.secrets = [secret];
  }

  write(line: string): void {
    let text = line;
    for (const secret of this.secrets) text = text.split(secret).join("<token>");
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
