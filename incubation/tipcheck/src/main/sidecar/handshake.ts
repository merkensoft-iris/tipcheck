// The sidecar's ready handshake: one JSON line on stdout, `{"event":"ready","port":N}`, after it has
// bound 127.0.0.1:0. Stdout arrives in chunks that need not end on a line, so lines are reassembled
// before they are read; anything that is not the ready line is only logged.

/** The port from a ready line, or null for any other line. */
export function parseReadyLine(line: string): number | null {
  let msg: unknown;
  try {
    msg = JSON.parse(line.trim());
  } catch {
    return null;
  }
  if (typeof msg !== "object" || msg === null) return null;
  const { event, port } = msg as { event?: unknown; port?: unknown };
  if (event !== "ready" || typeof port !== "number" || !Number.isInteger(port)) return null;
  return port > 0 && port < 65536 ? port : null;
}

/** Reassembles whole lines from stream chunks; a partial last line waits for the next chunk. */
export class LineSplitter {
  private pending = "";

  /** `clean` is run over a runaway line before it is cut, so that a cut never halves a secret. */
  constructor(private readonly clean: (text: string) => string = (text) => text) {}

  /** The complete lines in `chunk` (plus whatever was pending), without their line endings. */
  push(chunk: string): string[] {
    const text = this.pending + chunk;
    const parts = text.split(/\r?\n/);
    this.pending = parts.pop() ?? "";
    // A runaway line with no newline must not grow without bound.
    if (this.pending.length > 64 * 1024) this.pending = this.clean(this.pending).slice(-64 * 1024);
    return parts.filter((line) => line.length > 0);
  }

  /** Whatever is left when the stream ends. */
  flush(): string[] {
    const rest = this.pending;
    this.pending = "";
    return rest ? [rest] : [];
  }
}
