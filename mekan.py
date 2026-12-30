#!/usr/bin/python3.14
"""MeKan: a small single-user kanban board. This is the program entry point.

Usage: mekan.py [DIRECTORY] [--host HOST] [--port PORT]

It reads the command line, takes the directory lock, sets up logging, asks the
store to load and repair the working directory, and starts Flask's built-in
server (threaded, never in debug mode).
"""

import argparse
import fcntl
import ipaddress
import logging
import logging.handlers
import os
import signal
import sys
from pathlib import Path

# Only the standard library and yaml here: files.py needs libyaml at import
# time, so it is imported after check_environment().
import yaml

log = logging.getLogger("mekan")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="mekan.py", description="MeKan kanban board")
    parser.add_argument("directory", nargs="?", default=".",
                        help="working directory with the board data (default: .)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="IP address to listen on, or localhost (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8085,
                        help="port to listen on (default: 8085)")
    args = parser.parse_args(argv)
    if args.host != "localhost":
        try:
            ipaddress.ip_address(args.host)
        except ValueError:
            parser.error(f"--host must be an IP address or localhost, not {args.host!r}")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    return args


def check_environment() -> None:
    """Stop with a clear message if PyYAML lacks its libyaml bindings."""
    if not hasattr(yaml, "CSafeLoader") or not hasattr(yaml, "CSafeDumper"):
        print("PyYAML without libyaml bindings: install python314-PyYAML from Tumbleweed",
              file=sys.stderr)
        sys.exit(1)


def acquire_lock(workdir: Path):
    """An exclusive lock on .mekan.lock; the returned file must stay open."""
    lock_file = open(workdir / ".mekan.lock", "a")  # noqa: SIM115 (kept open on purpose)
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(f"Another MeKan instance uses {workdir}", file=sys.stderr)
        sys.exit(1)
    return lock_file


def setup_logging(workdir: Path) -> None:
    """mekan.log (rotating, 1 MB, three old files) plus the console."""
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        workdir / "mekan.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    console = logging.StreamHandler()
    root = logging.getLogger()
    for handler in (file_handler, console):
        handler.setFormatter(formatter)
        root.addHandler(handler)
    root.setLevel(logging.INFO)
    # Flask's per-request lines would push the useful lines out of the rotation.
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


def _stop(_signum, _frame):
    # Werkzeug's serve_forever catches KeyboardInterrupt and returns normally,
    # so SIGTERM (kill, systemd) ends MeKan like Ctrl-C does.
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    os.umask(0o077)  # every file and directory MeKan creates is private
    check_environment()
    import store  # needs libyaml, so only after check_environment()
    import web

    workdir = Path(args.directory).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    lock_file = acquire_lock(workdir)  # before logging: never write another instance's log
    setup_logging(workdir)

    try:
        data = store.Store.open(workdir)
    except store.StartupError as e:
        log.error("startup failed: %s", e)
        return 1

    host_text = f"[{args.host}]" if ":" in args.host else args.host
    counts = data.area_counts()
    log.info("MeKan %s started: directory %s, address http://%s:%d, %d columns, "
             "%d cards on the board, parked: %s, %d repairs, %d files set aside",
             data.version, workdir, host_text, args.port, len(data.columns), len(data.cards),
             ", ".join(f"{name} {n}" for name, n in counts.items()),
             len(data.repairs), data.broken_count)
    if args.host.lower() not in web.LOOPBACK:
        log.warning("MeKan has no authentication and is reachable from the network.")

    signal.signal(signal.SIGTERM, _stop)
    app = web.create_app(data, args.host)
    started = False
    try:
        app.run(args.host, args.port, threaded=True, debug=False, use_reloader=False,
                load_dotenv=False)
        started = True
    except SystemExit:
        # Werkzeug prints its own message (for example a port in use) and exits.
        log.error("start failed on %s:%d", host_text, args.port)
        return 1
    finally:
        if started:
            with data.lock:  # request threads are not waited for; let a change finish
                log.info("MeKan stopped")
        lock_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
