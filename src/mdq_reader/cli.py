"""`mdq-reader`: a DEVELOPMENT tool for checking documents and the server by hand. It is not the product:
the reader is the browser page (R1.4), later the Tauri app (R7), and nothing in the app depends on this module.

`mdq-reader render FILE [--root DIR] [-o OUT.html] [--open]` (R1.2) compiles one document with mdq, renders it
to sanitised HTML and writes a standalone page.
`mdq-reader serve FILE|FOLDER [--root DIR] [--port N] [--open]` (R1.3, R1.5, R2.1) starts the local server on
127.0.0.1 with a per-launch token; `--open` also opens the page in the default browser once the server is ready.
A FOLDER is opened as the project root and shows its index document (index.mdq, index.md, README...), if any.

`mdq-reader check FILE|FOLDER [--root DIR]` (R2.5) follows links from the document (or the folder's index
document) through every reachable document and prints compile problems and broken links. Exit 0 clean, 1
problems, 2 usage error.

Exit codes for `render`: 0 rendered without problems, 1 the document has problems (shown on the page and on
stderr), 2 usage error.
"""
from __future__ import annotations

import argparse
import signal
import sys
import tempfile
import threading
import time
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from mdq_reader.host.packages import PackageStore, compile_document
from mdq_reader.host.snapshots import recorded
from mdq_reader.launch import LaunchError, bind_loopback, default_root, locate_file, locate_folder
from mdq_reader.render.html import render
from mdq_reader.render.page import format_diagnostic, page

__all__ = ["bind_loopback", "default_root", "main"]  # the last two re-exported from launch.py (R7.1)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mdq-reader", description="mdq_reader development tool: render or serve one document for testing by hand.")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("render", help="compile one document and write it as a standalone HTML page")
    r.add_argument("file", type=Path, help="the .md or .mdq file")
    r.add_argument("--root", type=Path, help="folder the document may read from (default: its project folder, see default_root)")
    r.add_argument("-o", "--output", type=Path, help="write the page here (default: stdout, or a temp file with --open)")
    r.add_argument("--open", action="store_true", help="open the page in the default browser")
    r.add_argument("--plain", action="store_true", help="mdq's plain-Markdown fallbacks instead of rich rendering")
    s = sub.add_parser("serve", help="serve a document or a project folder through the local API (127.0.0.1 only)")
    s.add_argument("file", type=Path, help="the .md or .mdq file, or a project folder")
    s.add_argument("--root", type=Path, help="folder the server may read from (default: its project folder, see default_root)")
    s.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: a free one)")
    s.add_argument("--open", action="store_true", help="open the page in the default browser once ready")
    c = sub.add_parser("check", help="list problems and broken links in every document reachable from FILE or FOLDER")
    c.add_argument("file", type=Path, help="the .md or .mdq file, or a project folder")
    c.add_argument("--root", type=Path, help="folder documents may read from (default: as for serve)")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    args.in_process = argv is not None  # called from Python (tests) rather than as the `mdq-reader` command
    commands = {"serve": _serve, "render": _render, "check": _check}
    return commands[args.command](args)


def _locate(file_arg: Path, root_arg: Path | None) -> tuple[Path, str] | None:
    """(root, entry relative to root), or None after printing a usage error."""
    try:
        return locate_file(file_arg, root_arg)
    except LaunchError as e:
        print(f"mdq-reader: {e}", file=sys.stderr)
        return None


def _locate_folder(folder_arg: Path, root_arg: Path | None) -> tuple[Path, str | None] | None:
    """(root, its index document or None) for `serve FOLDER`, or None after printing a usage error."""
    try:
        return locate_folder(folder_arg, root_arg)
    except LaunchError as e:
        print(f"mdq-reader: {e}", file=sys.stderr)
        return None


def _check(args: argparse.Namespace) -> int:
    from mdq_reader.check import check_project

    located = _locate_folder(args.file, args.root) if args.file.is_dir() else _locate(args.file, args.root)
    if located is None:
        return 2
    root, entry = located
    results = check_project(root, entry)
    problems = 0
    for diagnostics in results.values():
        for d in diagnostics:
            if d.severity == "info":  # R6.4: e.g. an encrypted package that was not checked
                print(f"note: {format_diagnostic(d)}", file=sys.stderr)
                continue
            problems += 1
            print(f"{d.severity}: {format_diagnostic(d)}")
            if d.hint:
                print(f"  hint: {d.hint}")
    print(f"{len(results)} documents checked from {root}, {problems} problems", file=sys.stderr)
    return 1 if problems else 0


def _render(args: argparse.Namespace) -> int:
    located = _locate(args.file, args.root)
    if located is None:
        return 2
    root, entry = located
    file = root / entry

    rich = not args.plain
    store = PackageStore(root)
    entry = store.canonical(entry)  # R6: a package renders its entrypoint
    _, outcome = compile_document(store, entry, rich=rich, snapshot=recorded(root, entry))  # R5.2: replayed, never fetched
    for d in outcome.diagnostics:
        print(format_diagnostic(d), file=sys.stderr)
        if d.hint:
            print(f"  hint: {d.hint}", file=sys.stderr)
    body = render(outcome.markdown, rich=rich) if outcome.markdown is not None else ""
    # <base> makes relative image links resolve against the document root, wherever the page is written.
    html = page(file.name, body, outcome.diagnostics, base_href=root.as_uri() + "/")

    output: Path | None = args.output
    if output is None and args.open:
        with tempfile.NamedTemporaryFile("w", suffix=".html", prefix="mdq-reader-", delete=False) as f:
            output = Path(f.name)
    if output is None:
        sys.stdout.write(html)
    else:
        output.write_text(html, encoding="utf-8")
        print(f"wrote {output}", file=sys.stderr)
        if args.open:
            webbrowser.open(output.resolve().as_uri())
    return 1 if outcome.diagnostics else 0



def _serve(args: argparse.Namespace) -> int:
    # Imported here so `render` doesn't pay for loading the web stack.
    import uvicorn

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import TOKEN_HEADER, Guard, new_token

    located = _locate_folder(args.file, args.root) if args.file.is_dir() else _locate(args.file, args.root)
    if located is None:
        return 2
    root, entry = located
    try:
        sock = bind_loopback(args.port)
    except OSError as e:
        print(f"mdq-reader: cannot listen on 127.0.0.1:{args.port}: {e.strerror}", file=sys.stderr)
        return 2
    port = sock.getsockname()[1]
    token = new_token()
    from mdq_reader.host.policy import UserPolicy
    from mdq_reader.host.userdir import prepare as prepare_user_dir

    user_dir = prepare_user_dir()
    app = create_app(root, entry, Guard(port, token), user=UserPolicy(user_dir))

    base = f"http://127.0.0.1:{port}"
    print(
        f"mdq-reader serving {entry or 'a folder with no index document'} from {root}\n"
        f"  open: {base}/#t={token}\n"
        f"  (127.0.0.1 only; Ctrl+C to stop)\n"
        f"  network settings: {user_dir} (MDQ_READER_HOME)\n"
        f"  token: {token}\n\n"
        f"Try:\n"
        f"  curl -s -X POST {base}/api/render -H '{TOKEN_HEADER}: {token}' -H 'Content-Type: application/json' -d '{{}}'\n",
        file=sys.stderr,
        flush=True,
    )
    # lifespan="off": the app has no startup/shutdown hooks, and with them on, Ctrl+C logged a CancelledError.
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", server_header=False, lifespan="off"))
    if args.open:
        open_when_started(server, f"{base}/#t={token}")
    # Ctrl+C is the normal way out, however many times it is pressed (R4.10). uvicorn handles SIGINT while it runs,
    # then puts back the handler it found and re-sends every SIGINT it caught. With Python's default handler that
    # raised KeyboardInterrupt, and a press arriving in that gap killed the process (exit -2 on macOS). Our own
    # handler only asks the server to stop, and SIGINT is ignored once the server has stopped.
    def stop(_signum: int, _frame: object) -> None:
        server.should_exit = True

    in_charge = threading.current_thread() is threading.main_thread()  # only the main thread may set handlers
    previous = signal.signal(signal.SIGINT, stop) if in_charge else None
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        pass  # only if another handler was in charge; still the normal way out
    finally:
        if in_charge:
            signal.signal(signal.SIGINT, signal.SIG_IGN)
    print("\nmdq-reader: stopped", file=sys.stderr)
    if in_charge and getattr(args, "in_process", False):
        signal.signal(signal.SIGINT, previous)  # give Ctrl+C back to a Python caller; the command just exits
    return 0


def open_when_started(server: object, url: str, timeout: float = 10.0) -> threading.Thread:
    """Open `url` in the default browser as soon as `server.started` is true (uvicorn sets it once it accepts
    connections), so the page never loads before the server can answer. Runs in a background thread because
    `server.run()` blocks the main one; gives up quietly after `timeout` seconds."""

    def wait_and_open() -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if getattr(server, "started", False):
                webbrowser.open(url)
                return
            time.sleep(0.05)

    thread = threading.Thread(target=wait_and_open, name="mdq-reader-open", daemon=True)
    thread.start()
    return thread


if __name__ == "__main__":
    raise SystemExit(main())
