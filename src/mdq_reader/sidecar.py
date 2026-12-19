"""The desktop app's backend (R7.1): the same locked-down server as `mdq-reader serve`, run by the desktop shell as
a child process ("sidecar") and talked to through a tiny line protocol. The shell never imports Python; it only
starts this program, reads ONE line from its stdout, and opens the address in that line in its window.

    python -m mdq_reader.sidecar PATH [--root DIR]
    python -m mdq_reader.sidecar --self-test

Protocol (stdout, one line, UTF-8, then nothing else is ever written to stdout):
    MDQ-READER-READY {"protocol": 1, "url": "http://127.0.0.1:PORT/#t=TOKEN", "port": PORT, "root": "...",
                      "entry": "index.mdq" | null, "version": "..."}
  once the server accepts connections, or
    MDQ-READER-ERROR {"protocol": 1, "code": "MDQ_READER_...", "message": "..."}
  and exit 2 if PATH cannot be opened (missing, outside --root) or 127.0.0.1 has no free port.
Logs go to stderr.

Lifetime: the sidecar stops when its stdin is closed. The shell keeps the write end of that pipe open and never
writes to it, so if the shell exits or crashes for any reason the operating system closes the pipe and the server
stops; it can never outlive the app. SIGTERM and Ctrl+C also stop it. Exit 0 after a normal stop.

`--self-test` checks that a bundled build (R7.2) has everything it needs (mdq's compiled core, the page and its
vendored assets, a real compile) and prints one JSON object; exit 0 if all is well, 1 otherwise.

Nothing in here knows which shell started it: a hosted web app could run the same server another way.
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import IO

from mdq_reader import __version__
from mdq_reader.launch import LaunchError, bind_loopback, locate

__all__ = ["ERROR", "PROTOCOL", "READY", "main", "self_test"]

PROTOCOL = 1
READY = "MDQ-READER-READY"
ERROR = "MDQ-READER-ERROR"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mdq-reader-sidecar", description="mdq_reader desktop backend (started by the app).")
    p.add_argument("path", type=Path, nargs="?", help="the .md, .mdq or package file, or a project folder")
    p.add_argument("--root", type=Path, help="folder documents may read from (default: as for `mdq-reader serve`)")
    p.add_argument("--self-test", action="store_true", help="check this build has what it needs, print JSON, exit")
    return p


def _say(out: IO[str], kind: str, payload: dict[str, object]) -> None:
    out.write(f"{kind} {json.dumps({'protocol': PROTOCOL, **payload}, ensure_ascii=False)}\n")
    out.flush()


def main(argv: Sequence[str] | None = None, *, stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    """Run the sidecar. `stdin`/`stdout` default to the process's own; tests pass pipes."""
    args = _parser().parse_args(argv)
    out = sys.stdout if stdout is None else stdout
    if args.self_test:
        report = self_test()
        out.write(json.dumps(report, indent=2) + "\n")
        out.flush()
        return 0 if report["ok"] else 1
    if args.path is None:
        _say(out, ERROR, {"code": "MDQ_READER_USAGE", "message": "no file or folder to open"})
        return 2
    try:
        root, entry = locate(args.path, args.root)
    except LaunchError as e:
        _say(out, ERROR, {"code": "MDQ_READER_NOT_FOUND", "message": str(e)})
        return 2
    try:
        sock = bind_loopback()
    except OSError as e:
        _say(out, ERROR, {"code": "MDQ_READER_NO_PORT", "message": f"cannot listen on 127.0.0.1: {e.strerror}"})
        return 2
    return _run(root, entry, sock, sys.stdin if stdin is None else stdin, out)


def _run(root: Path, entry: str | None, sock: object, stdin: IO[str], out: IO[str]) -> int:
    # Imported here so --self-test and usage errors stay fast.
    import uvicorn

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import Guard, new_token
    from mdq_reader.host.policy import UserPolicy
    from mdq_reader.host.userdir import prepare as prepare_user_dir

    port = sock.getsockname()[1]
    token = new_token()
    app = create_app(root, entry, Guard(port, token), user=UserPolicy(prepare_user_dir()), desktop=True)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", server_header=False, lifespan="off"))

    def stop(*_: object) -> None:
        server.should_exit = True

    def announce_when_started() -> None:
        while not server.started and not server.should_exit:
            time.sleep(0.02)
        if server.started:
            _say(out, READY, {"url": f"http://127.0.0.1:{port}/#t={token}", "port": port, "root": str(root),
                              "entry": entry, "version": __version__})

    def stop_when_stdin_closes() -> None:
        # read() returns only at end of file, i.e. when the shell (the pipe's other end) has gone.
        try:
            while stdin.read(4096):
                pass  # the shell never writes; anything written is ignored
        except (OSError, ValueError):
            pass
        stop()

    threading.Thread(target=announce_when_started, name="sidecar-ready", daemon=True).start()
    threading.Thread(target=stop_when_stdin_closes, name="sidecar-stdin", daemon=True).start()
    in_charge = threading.current_thread() is threading.main_thread()  # only the main thread may set handlers
    if in_charge:
        previous = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        server.run(sockets=[sock])
    finally:
        if in_charge:
            for s, handler in previous.items():
                signal.signal(s, handler)
    print("mdq-reader-sidecar: stopped", file=sys.stderr)
    return 0


def self_test() -> dict[str, object]:
    """What a bundled build needs, each checked for real. `ok` is true only if every check passed."""
    checks: dict[str, object] = {}

    def check(name: str, fn: object) -> None:
        try:
            checks[name] = {"ok": True, "detail": fn()}
        except Exception as e:  # noqa: BLE001 - each failure is reported, not raised
            checks[name] = {"ok": False, "detail": f"{type(e).__name__}: {e}"}

    def compiled() -> str:
        from mdq_reader.host.mdq_adapter import rich_profile_supported, unit_catalogue_version

        if not rich_profile_supported():
            raise RuntimeError("this mdq build has no rich export profile")
        return f"rich profile, unit catalogue {unit_catalogue_version()}"

    def trash() -> str:
        # R20.7: Delete to Trash needs send2trash's module for this system (on macOS, pyobjc's Foundation)
        from send2trash import send2trash

        return f"{send2trash.__module__}"

    def page() -> str:
        from mdq_reader.api.app import STATIC_DIR

        needed = ["index.html", "api.js", "main.js", "app.css", "theme.css", "vendor/VENDOR.json"]
        missing = [n for n in needed if not (STATIC_DIR / n).is_file()]
        for folder in ("vendor/katex", "vendor/mermaid"):
            if not any((STATIC_DIR / folder).rglob("*.js")):
                missing.append(folder)
        if missing:
            raise FileNotFoundError(", ".join(missing))
        return str(STATIC_DIR)

    def renders() -> str:
        from mdq_reader.render.html import render

        html = render("# Hi\n\n$x^2$ and <script>alert(1)</script>\n", rich=True)
        if "<h1" not in html or "<script" in html:
            raise RuntimeError(f"unexpected HTML: {html[:200]}")
        return "markdown-it-py + nh3"

    def server_stack() -> str:
        import fastapi
        import uvicorn

        return f"fastapi {fastapi.__version__}, uvicorn {uvicorn.__version__}"

    def https() -> str:
        # Refresh (R5.4) checks certificates against the operating system's trust store; that needs its native
        # bindings in the bundle. Only builds the TLS context: no network.
        from mdq_reader.host import transport

        return type(transport._trust_store_context()).__module__

    check("mdq", compiled)
    check("page", page)
    check("render", renders)
    check("server", server_stack)
    check("https", https)
    check("trash", trash)
    return {"ok": all(c["ok"] for c in checks.values()), "version": __version__,
            "python": sys.version.split()[0], "frozen": bool(getattr(sys, "frozen", False)), "checks": checks}


if __name__ == "__main__":
    raise SystemExit(main())
