"""The only module that talks to the mdq library (public API only, never `mdq._internal`).

Everything else in the reader sees `Outcome` and `Diagnostic`, so a rename in mdq, or the M7 port to Rust,
changes this file alone.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePath

import mdq

from mdq_reader.host.diagnostics import Diagnostic

__all__ = ["PROFILE", "Outcome", "compile_file"]

# GFM keeps tables, task lists and strikethrough in the exported Markdown, and leaves `$maths$` as written
# (the `commonmark` profile turns maths into code spans).
PROFILE = "gfm"


@dataclass(frozen=True)
class Outcome:
    """The result of compiling one document: Markdown to render, or None if compiling failed."""

    markdown: str | None
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def ok(self) -> bool:
        return self.markdown is not None


def compile_file(root: str | os.PathLike[str], path: str | PurePath) -> Outcome:
    """Compile the document `path` (relative to `root`, `/`-separated) offline.

    File access is confined to `root` by mdq itself: absolute paths, `..` escapes and symlinks leading out are
    reported as MDQ_SECURITY_DENIED. Problems in the document become diagnostics; only programming errors
    (a bad `root`, a wrong argument type) raise.
    """
    root_path = Path(root)
    if not root_path.is_dir():
        raise ValueError(f"root is not a directory: {root_path}")
    if isinstance(path, PurePath):
        path = path.as_posix()
    if not isinstance(path, str):
        raise TypeError("path must be a str or a path")

    try:
        result = mdq.compile(path, mdq.DirectoryFS(root_path), profile=PROFILE)
    except mdq.MdqError as e:
        # Only document problems are caught: any other exception is a bug and should surface as a traceback.
        return Outcome(None, (_diagnostic(e),))
    return Outcome(result.markdown)


LEAVES_ROOT_HINT = (
    "The document reads a file outside the folder it was opened with. "
    "Open its project folder instead (mdq-reader: --root DIR)."
)


def _diagnostic(e: mdq.MdqError) -> Diagnostic:
    message = str(e)
    hint = None
    # A `..` path that leaves the root usually means the root is too narrow, not that the document is hostile.
    if e.code == "MDQ_SECURITY_DENIED" and message.endswith("leaves the root") and e.path is not None:
        hint = LEAVES_ROOT_HINT
    return Diagnostic(code=e.code, message=message, path=e.path, line=e.line, column=e.column, hint=hint)
