"""A project folder as the reader shows it: which documents it holds, and which one opens first (R2.1).

Only names are read here, never file contents (except the first bytes of a `.mdq`, to tell a package from a text
document, R6.2). Everything stays under the root: hidden entries (`.git`,
`.mdq.yaml`, ...) and symbolic links are skipped, so the list can never point outside it or loop.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from mdq_reader.host.diagnostics import Diagnostic
from mdq_reader.host.packages import PackageStore, is_package_file

__all__ = ["DOCUMENT_SUFFIXES", "ENTRY_NAMES", "MAX_DEPTH", "MAX_ENTRIES", "MAX_SOURCE_BYTES", "SOURCE_SUFFIXES",
           "Source", "SourceError", "Tree", "TreeEntry", "default_entry", "file_kind", "is_document",
           "list_documents", "list_files", "read_source"]

DOCUMENT_SUFFIXES = (".md", ".mdq", ".mdq.age")  # .mdq.age: an encrypted package (R6)
# Opened first when a folder is opened without naming a document, in this order.
ENTRY_NAMES = ("index.mdq", "index.md", "README.mdq", "README.md", "readme.md")
# Folders that never hold a project's own documents but can be huge.
SKIP_FOLDERS = frozenset({"node_modules", "__pycache__", "target", "venv"})
MAX_ENTRIES = 5000  # a bigger folder is listed in part (`truncated`) rather than freezing the page
MAX_DEPTH = 32


@dataclass(frozen=True)
class TreeEntry:
    path: str  # root-relative, `/`-separated
    # "dir" | "doc" | "package" (a `.mdq` package, R6.2: opens its entrypoint); with every file (R9.2) also
    # "data" (a text file the source view shows), "image" or "other"
    kind: str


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
                found.append(TreeEntry(path, "package" if is_package_file(Path(child.path)) else "doc"))
        return found

    out = walk(root_path, "", 0)
    return Tree(tuple(out), truncated)


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")


def file_kind(file: Path) -> str:
    """What the Explorer shows a file as (R9.2). Reads at most a package's first bytes."""
    name = file.name.lower()
    if is_document(name):
        return "package" if is_package_file(file) else "doc"
    if name.endswith(SOURCE_SUFFIXES):
        return "data"
    if name.endswith(IMAGE_SUFFIXES):
        return "image"
    return "other"


def list_files(root: str | os.PathLike[str]) -> Tree:
    """R9.2, the Explorer: EVERY file and folder under `root` (a project at any depth), not only documents, so
    images, data and files copied in (R9.5) show too. Same rules as `list_documents`: hidden entries, symbolic
    links and huge tool folders are skipped, at most MAX_DEPTH levels and MAX_ENTRIES entries (folders count too,
    so an enormous empty tree cannot freeze the page)."""
    root_path = Path(root)
    if not root_path.is_dir():
        raise ValueError(f"root is not a directory: {root_path}")
    count = 0
    truncated = False

    def walk(folder: Path, prefix: str, depth: int) -> list[TreeEntry]:
        nonlocal count, truncated
        found: list[TreeEntry] = []
        try:
            with os.scandir(folder) as it:
                children = sorted(it, key=_sort_key)
        except OSError:
            return found
        for child in children:
            if truncated:
                break
            name = child.name
            if name.startswith(".") or child.is_symlink():
                continue
            is_dir = child.is_dir(follow_symlinks=False)
            if is_dir and (name in SKIP_FOLDERS or depth >= MAX_DEPTH):
                continue
            if not is_dir and not child.is_file(follow_symlinks=False):
                continue  # sockets, devices, ...
            if count >= MAX_ENTRIES:
                truncated = True
                break
            count += 1
            path = f"{prefix}{name}"
            if is_dir:
                found.append(TreeEntry(path, "dir"))
                found.extend(walk(Path(child.path), f"{path}/", depth + 1))
            else:
                found.append(TreeEntry(path, file_kind(Path(child.path))))
        return found

    entries = walk(root_path, "", 0)
    return Tree(tuple(entries), truncated)


def default_entry(root: str | os.PathLike[str], folder: str = "") -> str | None:
    """The document to open first in `folder` (root-relative): index.mdq, index.md, README... or None."""
    base = Path(root) / folder
    for name in ENTRY_NAMES:
        candidate = base / name
        if candidate.is_file() and not candidate.is_symlink():
            return f"{folder.strip('/')}/{name}" if folder.strip("/") else name
    return None


# --- source files (R2.4) -------------------------------------------------------------------------------------

# Text files the source view may show: documents and what they read (metadata, data, bibliographies).
SOURCE_SUFFIXES = (*DOCUMENT_SUFFIXES, ".yaml", ".yml", ".json", ".bib", ".csv", ".tsv", ".txt", ".toml")
MAX_SOURCE_BYTES = 2 * 1024 * 1024  # a bigger file is shown in part


class SourceError(Exception):
    """The file cannot be shown; `code` is an MDQ_READER_* diagnostic code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Source:
    path: str
    text: str
    truncated: bool = False
    # R13.1: the text is the file exactly (whole, valid UTF-8), so editing it and saving changes nothing else
    exact: bool = False


def _decode(data: bytes) -> tuple[str, bool]:
    try:
        return data.decode("utf-8"), True
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace"), False


def read_source(root: str | os.PathLike[str], path: str, store: PackageStore | None = None) -> Source:
    """The text of the root-relative file `path`, for showing it (never for compiling: mdq reads its own files).

    Only text types in SOURCE_SUFFIXES, only under `root` (symlinks and `..` resolved first), at most
    MAX_SOURCE_BYTES. Invalid UTF-8 shows as U+FFFD instead of failing, so a broken file can still be looked at.
    R6.2: a member of a package (`report.mdq/sections/costs.md`) is read from the package; a package itself is not
    text (its manifest and documents are).
    """
    root_path = Path(root).resolve()
    if not isinstance(path, str) or not path or "\0" in path:
        raise SourceError("MDQ_READER_NOT_FOUND", "no such file")
    store = PackageStore(root_path) if store is None else store
    where = store.locate(path)
    if where.package is not None and where.member == "":
        raise SourceError("MDQ_READER_NOT_TEXT", "a package is an archive: open its manifest.yaml or its documents")
    if not path.lower().endswith(SOURCE_SUFFIXES) or path.lower().endswith(".mdq.age"):
        raise SourceError("MDQ_READER_NOT_TEXT", "the source view shows documents, metadata and data files only")
    if where.package is not None:
        member = store.member_bytes(path)
        if member is None:
            opened = store.open(where.package)
            if isinstance(opened, Diagnostic):
                raise SourceError(opened.code, opened.message)
            raise SourceError("MDQ_READER_NOT_FOUND", "no such file in the package")
        clean = "/".join(p for p in path.strip("/").split("/") if p not in ("", "."))
        cut = len(member) > MAX_SOURCE_BYTES
        text, exact = _decode(member[:MAX_SOURCE_BYTES])
        return Source(clean, text, cut, exact and not cut)
    target = (root_path / path.lstrip("/")).resolve()
    if not target.is_relative_to(root_path):
        raise SourceError("MDQ_READER_OUTSIDE_ROOT", "the file is outside the opened folder")
    if not target.is_file():
        raise SourceError("MDQ_READER_NOT_FOUND", "no such file")
    with open(target, "rb") as f:
        data = f.read(MAX_SOURCE_BYTES + 1)
    truncated = len(data) > MAX_SOURCE_BYTES
    text, exact = _decode(data[:MAX_SOURCE_BYTES])
    return Source(target.relative_to(root_path).as_posix(), text, truncated, exact and not truncated)
