// Where main keeps the Upstox app's keys and the access token: sealed with Electron's safeStorage,
// whose key lives in the OS keychain (macOS Keychain, Windows DPAPI, the Secret Service or KWallet
// on Linux). Only the sealed bytes touch the disk, one file per secret under the user-data
// directory's `credentials/` (0700, each file 0600) - never in the store, the sidecar's log, the
// repository's data/ or anything the sidecar is handed. A Linux desktop with no keyring makes
// safeStorage fall back to a fixed password; that is refused, not used.
//
// No Electron import: `Seal` is the part of safeStorage this needs, so the tests seal with a fake.

import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

/** The part of Electron's safeStorage the vault uses. */
export interface Seal {
  isEncryptionAvailable(): boolean;
  encryptString(plain: string): Buffer;
  decryptString(sealed: Buffer): string;
  /** Linux only in Electron; "basic_text" means no keyring and a hard-coded password. */
  getSelectedStorageBackend?(): string;
}

export type SecretName = "upstox-keys" | "upstox-session";

export class Vault {
  constructor(
    private readonly dir: string,
    private readonly seal: Seal,
    private readonly platform: NodeJS.Platform,
  ) {}

  /** Why nothing can be kept here, or null when the keychain is usable. Call only after app is ready. */
  problem(): string | null {
    if (!this.seal.isEncryptionAvailable()) return "this computer's keychain is not available to TipCheck";
    if (this.platform === "linux" && this.seal.getSelectedStorageBackend?.() === "basic_text") {
      return "no keyring (Secret Service or KWallet) is running, so nothing could be kept safely";
    }
    return null;
  }

  read(name: SecretName): string | null {
    const file = this.file(name);
    if (!existsSync(file) || this.problem()) return null;
    try {
      return this.seal.decryptString(readFileSync(file));
    } catch {
      // Sealed under a key this keychain no longer has (another user, a reset keychain): unusable.
      rmSync(file, { force: true });
      return null;
    }
  }

  write(name: SecretName, value: string): void {
    const problem = this.problem();
    if (problem) throw new Error(problem);
    mkdirSync(this.dir, { recursive: true, mode: 0o700 });
    chmodSync(this.dir, 0o700);
    const file = this.file(name);
    const tmp = `${file}.tmp`;
    writeFileSync(tmp, this.seal.encryptString(value), { mode: 0o600 });
    renameSync(tmp, file);
  }

  remove(name: SecretName): void {
    rmSync(this.file(name), { force: true });
  }

  private file(name: SecretName): string {
    return join(this.dir, `${name}.sealed`);
  }
}
