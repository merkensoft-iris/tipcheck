"""Start the sidecar: `python -m tipchecksidecar --db <file> --seed <pack>`.

The token comes from the `TIPCHECK_SIDECAR_TOKEN` environment variable, never the command line,
where any local user could read it from the process list. The server binds `127.0.0.1:0`, prints
one line on stdout, `{"event":"ready","port":N}`, and serves; everything else it says goes to
stderr. The store is prepared on a thread of its own, so the ready line does not wait for a
first-run seed load — `/health` says where that load is.

With `--watch-stdin` the sidecar also exits when its stdin closes, so it never outlives an app
that died without sending `POST /shutdown`.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import signal
import sys
import threading
from pathlib import Path

from .checks import CheckRuns
from .server import Sidecar
from .store import StoreState, prepare

TOKEN_ENV = "TIPCHECK_SIDECAR_TOKEN"
NSEFILINGS_ENV = "TIPCHECK_NSEFILINGS"
MIN_TOKEN_LENGTH = 32
HOST = "127.0.0.1"


def log(line: str) -> None:
    print(f"[sidecar] {line}", file=sys.stderr, flush=True)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tipcheck-sidecar",
        description="Serve the TipCheck store to the app, on loopback only.",
    )
    parser.add_argument("--db", required=True, type=Path,
                        help="the store file, under the app's user-data directory")
    parser.add_argument("--seed", required=True, type=Path,
                        help="the seed pack to build the store from when the file is not there")
    parser.add_argument("--watch-stdin", action="store_true",
                        help="exit when stdin closes (the app that started this one is gone)")
    parser.add_argument("--nsefilings", type=Path, default=os.environ.get(NSEFILINGS_ENV) or None,
                        help="trader-essence's libraries/nsefilings/src, the one tool allowed to ask NSE;"
                             f" without it the checks read only files already fetched (default: ${NSEFILINGS_ENV})")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token = os.environ.pop(TOKEN_ENV, "")
    if len(token) < MIN_TOKEN_LENGTH:
        log(f"refusing to start: {TOKEN_ENV} must hold a token of at least {MIN_TOKEN_LENGTH} characters")
        return 2
    if sys.version_info < (3, 12):
        log(f"refusing to start: Python 3.12 or newer is needed, this is {platform.python_version()}")
        return 2

    log(f"Python {platform.python_version()} on {platform.system()} {platform.machine()}"
        f", frozen={getattr(sys, 'frozen', False)}")
    store = StoreState(db=args.db.resolve(), seed=args.seed.resolve())
    try:
        server = Sidecar((HOST, 0), token, store, log=log,
                         checks=CheckRuns(store.db, args.nsefilings and args.nsefilings.resolve(), log=log))
    except OSError as exc:
        log(f"could not bind {HOST}:0: {exc}")
        return 1
    port = server.server_address[1]
    print(json.dumps({"event": "ready", "port": port}), flush=True)
    log(f"serving on {HOST}:{port}; store {store.db}")

    def prepare_and_say() -> None:
        prepare(store)
        log(f"store {json.dumps(store.as_dict())}")

    threading.Thread(target=prepare_and_say, name="prepare-store", daemon=True).start()
    if args.watch_stdin:
        threading.Thread(target=_exit_on_stdin_eof, args=(server,), daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: server.stop_soon())

    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    log("stopped")
    return 0


def _exit_on_stdin_eof(server: Sidecar) -> None:
    # The raw descriptor, not sys.stdin.buffer: a daemon thread parked inside the buffered reader
    # holds its lock, and the interpreter aborts on that lock when it finalises after a shutdown.
    try:
        fd = sys.stdin.fileno()
        while os.read(fd, 4096):
            pass
    except (OSError, ValueError):
        pass
    log("stdin closed: the app is gone, stopping")
    server.stop_soon()


if __name__ == "__main__":
    sys.exit(main())
