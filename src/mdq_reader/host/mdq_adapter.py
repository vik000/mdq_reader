"""The only module that talks to the mdq library (public API only, never `mdq._internal`).

Everything else in the reader sees `Outcome` and `Diagnostic`, so a rename in mdq, or the M7 port to Rust,
changes this file alone.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePath

import mdq

from mdq_reader.host.diagnostics import Diagnostic

__all__ = ["PROFILE", "RICH_PROFILE", "Outcome", "compile_file", "rich_profile_supported"]

# GFM keeps tables, task lists and strikethrough in the exported Markdown, and leaves `$maths$` as written
# (the `commonmark` profile turns maths into code spans). mdq applies its plain-Markdown fallbacks: details
# become a heading, columns are linearised, callouts become a quote with a bold label, highlights lose `==`.
PROFILE = "gfm"
# `gfm` WITHOUT those fallbacks (mdq E5.5): details, columns, optional extension containers, callouts and
# highlights stay as written, for the reader's rich renderer (R3). Everything else is evaluated as for `gfm`.
RICH_PROFILE = "rich"


@cache
def rich_profile_supported() -> bool:
    """True if this mdq build has the `rich` export profile. Older builds refuse it with a ValueError; the reader
    then compiles with `gfm` and shows mdq's plain fallbacks for the constructs above."""
    try:
        mdq.compile("probe.md", mdq.MemoryFS({"probe.md": "x\n"}), profile=RICH_PROFILE)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class Outcome:
    """The result of compiling one document: Markdown to render, or None if compiling failed."""

    markdown: str | None
    diagnostics: tuple[Diagnostic, ...] = ()
    profile: str = PROFILE  # the mdq export profile used: "rich" keeps rich constructs as written

    @property
    def ok(self) -> bool:
        return self.markdown is not None


def compile_file(root: str | os.PathLike[str], path: str | PurePath, *, rich: bool = True) -> Outcome:
    """Compile the document `path` (relative to `root`, `/`-separated) offline.

    `rich`: keep MDQ's rich constructs for the rich renderer (profile `rich`, when this mdq has it); False gives
    mdq's plain-Markdown fallbacks (profile `gfm`).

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

    profile = RICH_PROFILE if rich and rich_profile_supported() else PROFILE
    try:
        result = mdq.compile(path, mdq.DirectoryFS(root_path), profile=profile)
    except mdq.MdqError as e:
        # Only document problems are caught: any other exception is a bug and should surface as a traceback.
        return Outcome(None, (_diagnostic(e),), profile)
    return Outcome(result.markdown, (), profile)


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
