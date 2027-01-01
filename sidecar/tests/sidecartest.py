"""What the sidecar tests share: the paths, and a running sidecar process to talk to.

These live here rather than in conftest.py for the same reason the store's helpers do: another
package's tests have a conftest of their own, and importing `conftest` gets whichever loaded first.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "libraries" / "tipcheckstore" / "src"))
sys.path.insert(0, str(ROOT / "libraries" / "upstoxday" / "src"))
for package in ("nsebhavcopy", "tipcheckmarket", "tipcheckrecompute", "tipcheckxbrl", "tipcheckchecks"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))
sys.path.insert(0, str(ROOT / "sidecar" / "src"))

ENTRY = ROOT / "bin" / "tipcheck-sidecar"
SEED_DIR = ROOT / "seed" / "2026-12-v2"
TOKEN_HEADER = "X-Sidecar-Token"


@dataclass
class Running:
    proc: subprocess.Popen
    port: int
    token: str
    ready_line: str

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def call(self, path: str, *, method: str = "GET", token: str | None = "default"):
        """(status, JSON body) for one request; `token=None` sends no token header."""
        req = urllib.request.Request(self.url(path), method=method,
                                     data=b"" if method == "POST" else None)
        if token is not None:
            req.add_header(TOKEN_HEADER, self.token if token == "default" else token)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def wait_store(self, state: str = "ready", timeout: float = 180.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status, body = self.call("/health", token=None)
            if status == 200 and body["store"]["state"] == state:
                return body["store"]
            if body["store"]["state"] == "failed" and state != "failed":
                raise AssertionError(f"store failed: {body['store']['reason']}")
            time.sleep(0.1)
        raise AssertionError(f"store never reached {state}")

    def stop(self) -> int:
        if self.proc.poll() is None:
            try:
                self.call("/shutdown", method="POST")
            except OSError:
                pass
            try:
                return self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        return self.proc.wait()


def start(db: Path, seed: Path = SEED_DIR, *, token: str | None = None, extra=()) -> Running:
    """Start the sidecar the way the app does, and read its ready line."""
    token = token or secrets.token_hex(32)
    env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
    env.update({"TIPCHECK_SIDECAR_TOKEN": token, "PYTHONDONTWRITEBYTECODE": "1"})
    proc = subprocess.Popen(
        [sys.executable, str(ENTRY), "--db", str(db), "--seed", str(seed), *extra],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True,
    )
    line = proc.stdout.readline()
    if not line:
        proc.wait(timeout=10)
        raise AssertionError(f"no ready line; exit code {proc.returncode}")
    return Running(proc=proc, port=json.loads(line)["port"], token=token, ready_line=line)
