"""`mdq-reader` command line.

R1.2: `mdq-reader render FILE [--root DIR] [-o OUT.html] [--open]` compiles one document with mdq, renders
it to sanitised HTML and writes a standalone page. Later milestones add `serve` (R1.3) and the app (R1.5).

Exit codes: 0 rendered without problems, 1 the document has problems (shown on the page and on stderr),
2 usage error.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import webbrowser
from collections.abc import Sequence
from pathlib import Path

from mdq_reader.host.mdq_adapter import compile_file
from mdq_reader.render.html import render
from mdq_reader.render.page import format_diagnostic, page

__all__ = ["main"]


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mdq-reader", description="Read MDQ documents.")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("render", help="compile one document and write it as a standalone HTML page")
    r.add_argument("file", type=Path, help="the .md or .mdq file")
    r.add_argument("--root", type=Path, help="folder the document may read from (default: the file's folder)")
    r.add_argument("-o", "--output", type=Path, help="write the page here (default: stdout, or a temp file with --open)")
    r.add_argument("--open", action="store_true", help="open the page in the default browser")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return _render(args)


def _render(args: argparse.Namespace) -> int:
    file: Path = args.file.resolve()
    root: Path = (args.root or file.parent).resolve()
    if not root.is_dir():
        print(f"mdq-reader: --root is not a folder: {root}", file=sys.stderr)
        return 2
    if not file.is_relative_to(root):
        print(f"mdq-reader: {args.file} is not inside --root {root}", file=sys.stderr)
        return 2

    outcome = compile_file(root, file.relative_to(root).as_posix())
    for d in outcome.diagnostics:
        print(format_diagnostic(d), file=sys.stderr)
    body = render(outcome.markdown) if outcome.markdown is not None else ""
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


if __name__ == "__main__":
    raise SystemExit(main())
