"""Copy dropped files and folders into the project (R9.5).

The Explorer accepts files and folders dragged from the desktop. The page sends them here one at a time: a file
as the raw bytes of one request, a folder as a request that only creates it. Nothing is ever overwritten: a name
that is taken becomes "name 2", "name 3", ... (Victor's choice, see DECISIONS.md R9.5).

Everything stays under the root, like the rest of the reader:
- the target folder must be a real folder under the root, reached without symbolic links and without hidden
  folders (`.git`, `.mdq-reader`, ...), never inside a package;
- a name is one plain path component: no `/` or `\\`, no `.`/`..`, no control characters, not hidden;
- a file is written to a hidden temporary file first and only gets its name once it is complete, so a cut
  connection or a file over the size limit leaves nothing behind.
"""
from __future__ import annotations

import json
import os
import tempfile
import unicodedata
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

__all__ = ["MAX_COPY_BYTES", "MAX_NAME_BYTES", "Copied", "CopyError", "check_name", "document_name", "make_folder",
           "new_document",
           "recent_documents", "save_file", "skeleton", "target_folder", "unique_names"]

MAX_COPY_BYTES = 200 * 1024 * 1024  # one dropped file; bigger ones are refused, not cut short
MAX_NAME_BYTES = 255  # the longest name most file systems allow
MAX_TRIES = 1000  # "name 2" ... "name 1000", then give up rather than loop
# Suffixes kept whole when a number is added: "report 2.mdq.age", not "report.mdq 2.age".
COMPOUND_SUFFIXES = (".mdq.age", ".tar.gz", ".tar.bz2", ".tar.xz")
TEMP_PREFIX = ".mdq-reader-copy-"


class CopyError(Exception):
    """A copy the reader refuses. `status` is the HTTP status the API answers with."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Copied:
    path: str  # root-relative, `/`-separated: where the file or folder now is
    renamed: bool  # True if the dropped name was taken and a number was added


def check_name(name: str) -> str:
    """`name` if it is a single, visible file or folder name; CopyError otherwise."""
    if not name or name in (".", ".."):
        raise CopyError("MDQ_READER_BAD_NAME", "a name is needed")
    if "/" in name or "\\" in name or any(unicodedata.category(c) == "Cc" for c in name):
        raise CopyError("MDQ_READER_BAD_NAME", f"not a plain file name: {name!r}")
    if name.startswith("."):
        raise CopyError("MDQ_READER_BAD_NAME", f"hidden files are not copied: {name}")
    if name != name.strip():
        raise CopyError("MDQ_READER_BAD_NAME", f"a name cannot start or end with a space: {name!r}")
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        raise CopyError("MDQ_READER_BAD_NAME", f"name too long: {name[:40]}...")
    return name


def target_folder(root: Path, folder: str) -> Path:
    """The real folder that root-relative `folder` ("" = the root) names, if files may be copied into it."""
    root = Path(root).resolve()
    here = root
    for part in [p for p in folder.split("/") if p] if folder else []:
        if part in (".", "..") or part.startswith(".") or "\\" in part:
            raise CopyError("MDQ_READER_BAD_FOLDER", f"cannot copy into {folder!r}")
        here = here / part
        if here.is_symlink() or not here.is_dir():
            # A link could lead outside the root; a file (a package, R6) has no inside to copy to.
            raise CopyError("MDQ_READER_BAD_FOLDER", f"not a folder of this project: {folder}", status=404)
    if not here.resolve().is_relative_to(root):
        raise CopyError("MDQ_READER_BAD_FOLDER", f"not a folder of this project: {folder}", status=404)
    return here


def unique_names(name: str):
    """`name`, then "name 2", "name 3", ... with the suffix kept: "notes.md" -> "notes 2.md"."""
    lower = name.lower()
    suffix = next((s for s in COMPOUND_SUFFIXES if lower.endswith(s) and len(name) > len(s)), None)
    if suffix is None:
        dot = name.rfind(".")
        suffix = name[dot:] if dot > 0 else ""
    stem = name[: len(name) - len(suffix)]
    yield name
    for n in range(2, MAX_TRIES + 1):
        yield f"{stem} {n}{suffix}"


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(Path(root).resolve()).as_posix()


def make_folder(root: Path, folder: str, name: str, *, exact: bool = False) -> Copied:
    """Create folder `name` in `folder`, under a new name if it is taken. `exact` (R20.4, a name the user typed in
    the + menu): a taken name is refused instead (409), as for new documents."""
    parent = target_folder(root, folder)
    name = name.strip() if exact else name
    check_name(name)
    if exact:
        try:
            (parent / name).mkdir()
        except FileExistsError:
            raise CopyError("MDQ_READER_NAME_TAKEN", f"there is already something called {name} here",
                            status=409) from None
        return Copied(_relative(root, parent / name), renamed=False)
    for i, candidate in enumerate(unique_names(name)):
        try:
            (parent / candidate).mkdir()
        except FileExistsError:
            continue
        return Copied(_relative(root, parent / candidate), renamed=i > 0)
    raise CopyError("MDQ_READER_NAME_TAKEN", f"too many copies of {name} already", status=409)


def _claim(parent: Path, name: str) -> tuple[Path, bool]:
    """Reserve a free name in `parent` by creating it empty. O_EXCL makes "create only if it does not exist" one
    step, so two drops at once can never pick the same name."""
    for i, candidate in enumerate(unique_names(name)):
        try:
            fd = os.open(parent / candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            continue
        os.close(fd)
        return parent / candidate, i > 0
    raise CopyError("MDQ_READER_NAME_TAKEN", f"too many copies of {name} already", status=409)


async def save_file(root: Path, folder: str, name: str, chunks: AsyncIterator[bytes],
                    max_bytes: int = MAX_COPY_BYTES) -> Copied:
    """Write the bytes from `chunks` as file `name` in `folder`, under a new name if it is taken."""
    parent = target_folder(root, folder)
    check_name(name)
    fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=parent)  # hidden: the Explorer never lists it
    try:
        size = 0
        with os.fdopen(fd, "wb") as out:
            async for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise CopyError("MDQ_READER_TOO_BIG",
                                    f"{name} is bigger than {max_bytes // (1024 * 1024)} MiB", status=413)
                out.write(chunk)
        os.chmod(temp, 0o644)  # mkstemp makes it private (0600); a copied file is an ordinary file
        final, renamed = _claim(parent, name)
        os.replace(temp, final)  # replaces only the empty file _claim just made
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    return Copied(_relative(root, final), renamed)


# --- R13.6 new documents ----------------------------------------------------------------------------------------

NEW_SUFFIXES = (".mdq", ".md")
DEFAULT_SUFFIX = ".mdq"


def skeleton(name: str) -> bytes:
    """The first text of a new document called `name` ("Trip notes.mdq"): a title, ready to type under."""
    stem = name[: name.rfind(".")] if "." in name else name
    if name.lower().endswith(".mdq"):
        # a JSON string is a valid YAML scalar: a title with ":" or "#" stays one string
        return f"---\ntitle: {json.dumps(stem, ensure_ascii=False)}\n---\n\n# {stem}\n\n".encode()
    return f"# {stem}\n\n".encode()


def document_name(name: str, *, package: bool = False) -> str:
    """The file name a typed document name becomes: .mdq added unless it ends in .mdq or .md (a package always
    ends in .mdq); checked as a plain name without a colon."""
    name = name.strip()
    suffixes = (".mdq",) if package else NEW_SUFFIXES
    if not name.lower().endswith(suffixes):
        name += DEFAULT_SUFFIX
    check_name(name)
    if ":" in name:
        # mdq reads "a:b" as a scheme or drive letter and refuses it, so such a document could not be opened
        raise CopyError("MDQ_READER_BAD_NAME", f"a document name cannot have a colon: {name}")
    return name


def new_document(root: Path, folder: str, name: str, *, content: bytes | None = None,
                 package: bool = False) -> Copied:
    """Create the document `name` in `folder` with its first text. `name` without .mdq or .md gets .mdq. A name
    that is taken is refused (unlike a drop, the user typed this name: a silent "name 2" would surprise).
    R20.4: `content` replaces the first text (a new package's bytes); `package` makes the name end in .mdq."""
    parent = target_folder(root, folder)
    name = document_name(name, package=package)
    final = parent / name
    fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=parent)  # hidden: the Explorer never lists it
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(skeleton(name) if content is None else content)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temp, 0o644)
        try:
            # A hard link gives the complete file its name only if the name is free: never overwrites.
            os.link(temp, final)
        except FileExistsError:
            raise CopyError("MDQ_READER_NAME_TAKEN", f"there is already a file called {name} here", status=409)
        except OSError:
            # A file system without hard links: claim the name (O_EXCL), then move the full file over it.
            try:
                fd2 = os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                raise CopyError("MDQ_READER_NAME_TAKEN", f"there is already a file called {name} here",
                                status=409) from None
            os.close(fd2)
            os.replace(temp, final)
    finally:
        Path(temp).unlink(missing_ok=True)
    return Copied(_relative(root, final), renamed=False)


def recent_documents(root: Path, paths: list[str], limit: int = 15) -> list[dict[str, object]]:
    """The `limit` most recently changed of `paths` (root-relative documents): [{path, changed}] newest first,
    `changed` as `YYYY-MM-DDTHH:MM:SSZ`."""
    root = Path(root).resolve()
    found: list[tuple[int, str]] = []
    for path in paths:
        try:
            found.append((os.stat(root / path, follow_symlinks=False).st_mtime_ns, path))
        except OSError:
            continue
    found.sort(reverse=True)
    return [{"path": p, "changed": datetime.fromtimestamp(ns // 1_000_000_000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
            for ns, p in found[:limit]]
