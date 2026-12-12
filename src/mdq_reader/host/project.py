"""A project folder as the reader shows it: which documents it holds, and which one opens first (R2.1).

Only names are read here, never file contents. Everything stays under the root: hidden entries (`.git`,
`.mdq.yaml`, ...) and symbolic links are skipped, so the list can never point outside it or loop.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

__all__ = ["DOCUMENT_SUFFIXES", "ENTRY_NAMES", "MAX_DEPTH", "MAX_ENTRIES", "Tree", "TreeEntry", "default_entry",
           "is_document", "list_documents"]

DOCUMENT_SUFFIXES = (".md", ".mdq")
# Opened first when a folder is opened without naming a document, in this order.
ENTRY_NAMES = ("index.mdq", "index.md", "README.mdq", "README.md", "readme.md")
# Folders that never hold a project's own documents but can be huge.
SKIP_FOLDERS = frozenset({"node_modules", "__pycache__", "target", "venv"})
MAX_ENTRIES = 5000  # a bigger folder is listed in part (`truncated`) rather than freezing the page
MAX_DEPTH = 32


@dataclass(frozen=True)
class TreeEntry:
    path: str  # root-relative, `/`-separated
    kind: str  # "dir" | "doc"


@dataclass(frozen=True)
class Tree:
    entries: tuple[TreeEntry, ...]  # depth-first: a folder comes right before its contents
    truncated: bool = False


def is_document(name: str) -> bool:
    return name.lower().endswith(DOCUMENT_SUFFIXES)


def _sort_key(entry: os.DirEntry[str]) -> tuple[bool, str, str]:
    # Folders first, then files; case-insensitive, with the exact name breaking ties.
    return (not entry.is_dir(follow_symlinks=False), entry.name.casefold(), entry.name)


def list_documents(root: str | os.PathLike[str]) -> Tree:
    """Every document (.md, .mdq) under `root`, with the folders that lead to them. Folders holding no
    document are left out."""
    root_path = Path(root)
    if not root_path.is_dir():
        raise ValueError(f"root is not a directory: {root_path}")
    out: list[TreeEntry] = []
    count = 0
    truncated = False

    def walk(folder: Path, prefix: str, depth: int) -> list[TreeEntry]:
        nonlocal count, truncated
        found: list[TreeEntry] = []
        try:
            with os.scandir(folder) as it:
                children = sorted(it, key=_sort_key)
        except OSError:
            return found  # unreadable folder: show nothing from it rather than fail the whole list
        for child in children:
            if truncated:
                break
            name = child.name
            if name.startswith(".") or child.is_symlink():
                continue
            path = f"{prefix}{name}"
            if child.is_dir(follow_symlinks=False):
                if name in SKIP_FOLDERS or depth >= MAX_DEPTH:
                    continue
                inner = walk(Path(child.path), f"{path}/", depth + 1)
                if inner:
                    found.append(TreeEntry(path, "dir"))
                    found.extend(inner)
            elif child.is_file(follow_symlinks=False) and is_document(name):
                if count >= MAX_ENTRIES:
                    truncated = True
                    break
                count += 1
                found.append(TreeEntry(path, "doc"))
        return found

    out = walk(root_path, "", 0)
    return Tree(tuple(out), truncated)


def default_entry(root: str | os.PathLike[str], folder: str = "") -> str | None:
    """The document to open first in `folder` (root-relative): index.mdq, index.md, README... or None."""
    base = Path(root) / folder
    for name in ENTRY_NAMES:
        candidate = base / name
        if candidate.is_file() and not candidate.is_symlink():
            return f"{folder.strip('/')}/{name}" if folder.strip("/") else name
    return None
