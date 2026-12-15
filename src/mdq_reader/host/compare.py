"""Compare two versions of a file (R12.4): a line diff of their text, with Python's `difflib`.

A document or data file is one text. A package (versioned whole, R12.1) is compared member by member: the text
members as lines, any other member only as "changed". Bytes that are not UTF-8 are shown with U+FFFD, like the
source view. The answer is capped, so comparing two huge files cannot freeze the page.
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field

__all__ = ["MAX_LINES", "TEXT_SUFFIXES", "FileDiff", "diff_files", "diff_text"]

MAX_LINES = 20_000  # lines of diff output in one answer
CONTEXT = 3  # unchanged lines shown around a change
TEXT_SUFFIXES = (".md", ".mdq", ".yaml", ".yml", ".json", ".bib", ".csv", ".tsv", ".txt", ".toml")


@dataclass
class FileDiff:
    name: str  # the file, or the member of a package
    status: str  # same | changed | added | removed | binary (changed, not text)
    lines: list[dict[str, str]] = field(default_factory=list)  # {"op": " " | "+" | "-" | "@", "text": ...}


def _lines(data: bytes) -> list[str]:
    return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n").splitlines()


def diff_text(old: bytes, new: bytes, budget: int = MAX_LINES) -> list[dict[str, str]]:
    """The changed lines of `old` -> `new` with CONTEXT lines around them; "@" lines start each part (hunk)."""
    out: list[dict[str, str]] = []
    for line in difflib.unified_diff(_lines(old), _lines(new), n=CONTEXT, lineterm=""):
        if line.startswith(("---", "+++")) and not out:
            continue  # the two file-name headers: the page shows its own
        if len(out) >= budget:
            break
        op = line[:1]
        out.append({"op": "@", "text": line} if op == "@" else {"op": op, "text": line[1:]})
    return out


def diff_files(old: dict[str, bytes], new: dict[str, bytes], is_text) -> tuple[list[FileDiff], bool]:
    """Compare two sets of files ({name: bytes}). Returns the differing files (sorted) and whether the answer
    was cut short."""
    diffs: list[FileDiff] = []
    used = 0
    truncated = False
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if a == b:
            continue
        status = "added" if a is None else "removed" if b is None else "changed"
        d = FileDiff(name, status)
        if is_text(name):
            d.lines = diff_text(a or b"", b or b"", MAX_LINES - used)
            used += len(d.lines)
            if used >= MAX_LINES:
                truncated = True
        elif status == "changed":
            d.status = "binary"
        diffs.append(d)
        if truncated:
            break
    return diffs, truncated
