"""Manage the project's files from the Explorer: rename, duplicate, move, Trash (R20.5-R20.7).

The same rules as every other write of the reader:
- only files and folders under the root, reached without symbolic links, not hidden (`.git`, `.mdq-reader`, ...),
  never a file inside a package (a package is renamed or moved whole);
- nothing is ever overwritten: a taken name is refused (rename, move) or numbered (duplicate, whose name the user
  did not type);
- the reader's own data about a file follows it: its versions (R12), its unsaved draft (R13.3) and its recorded
  source values (R5) are kept under `.mdq-reader/<store>/<path>`, so they are moved with it. A duplicate starts
  with no history: its first save keeps its original, like any new file.

Python note for the reader of this code: `os.link(a, b)` gives the file `a` a second name `b` and fails if `b`
exists, so "link, then remove the old name" renames a file without ever replacing another one (a plain
`os.rename` silently replaces an existing file on macOS and Linux).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path, PurePosixPath

from mdq_reader.host.files import CopyError, check_name, target_folder, unique_names

__all__ = ["READER_STORES", "Moved", "duplicate", "move", "rename", "source_entry", "trash"]

# Where the reader keeps data about a path: (folder, suffix of a file's entry). A folder's data is the folder
# `<store>/<folder path>`; a file's is `<store>/<file path><suffix>` (versions: a folder per file).
READER_STORES = ((".mdq-reader/versions", ""), (".mdq-reader/drafts", ".json"), (".mdq-reader/snapshots", ".json"))
DOCUMENT_SUFFIXES = (".mdq", ".md")

_lock = threading.Lock()  # one rename or move at a time: the "is the name free?" check and the move go together


@dataclass(frozen=True)
class Moved:
    path: str  # root-relative, `/`-separated: where the file or folder is now
    kind: str  # "file" or "dir"
    history_kept: bool = True  # False if old reader data could not follow (another file's was in the way)


def _clean(path: str) -> PurePosixPath:
    if not isinstance(path, str) or not path or "\0" in path or "\\" in path:
        raise CopyError("MDQ_READER_NOT_FOUND", "no such file or folder", status=404)
    p = PurePosixPath(path)
    if p.is_absolute() or any(part in ("", ".", "..") for part in path.split("/")):
        raise CopyError("MDQ_READER_OUTSIDE_ROOT", f"not a path in this project: {path}", status=404)
    if any(part.startswith(".") for part in p.parts):
        raise CopyError("MDQ_READER_HIDDEN", f"hidden files are not changed: {path}", status=403)
    return p


def source_entry(root: Path, path: str) -> tuple[Path, str]:
    """(real path, "file" | "dir") of root-relative `path`, if the Explorer may change it; CopyError otherwise."""
    root = Path(root).resolve()
    p = _clean(path)
    here = root
    for i, part in enumerate(p.parts):
        here = here / part
        if here.is_symlink():
            raise CopyError("MDQ_READER_LINK", f"{path} goes through a symbolic link: not changed", status=403)
        if not here.exists():
            raise CopyError("MDQ_READER_NOT_FOUND", f"no such file or folder: {path}", status=404)
        if i < len(p.parts) - 1 and not here.is_dir():
            # a component is a file: `path` is inside a package (R6), which is changed whole
            raise CopyError("MDQ_READER_IN_PACKAGE", "a file inside a package is changed with its package",
                            status=403)
    if not here.resolve().is_relative_to(root) or here == root:
        raise CopyError("MDQ_READER_OUTSIDE_ROOT", f"not a file of this project: {path}", status=404)
    if here.is_dir():
        return here, "dir"
    if here.is_file():
        return here, "file"
    raise CopyError("MDQ_READER_NOT_FOUND", f"not a file or folder: {path}", status=404)


def _check_new_name(name: str, kind: str, old: str) -> str:
    name = check_name(name.strip() if isinstance(name, str) else name)
    if kind == "file" and old.lower().endswith(DOCUMENT_SUFFIXES) and ":" in name:
        # mdq reads "a:b" as a scheme or drive letter and refuses it, so such a document could not be opened
        raise CopyError("MDQ_READER_BAD_NAME", f"a document name cannot have a colon: {name}")
    return name


def _move_entry(src: Path, dst: Path, kind: str) -> None:
    """Give `src` the name `dst`, never replacing anything at `dst`."""
    same = dst.exists() and os.path.samefile(src, dst)  # a change of case only, on a case-insensitive disk
    if dst.exists() and not same:
        raise CopyError("MDQ_READER_NAME_TAKEN", f"there is already something called {dst.name} there", status=409)
    if same or kind == "dir":
        # A folder cannot be hard-linked. Under the lock nothing else of the reader writes here; the check above and
        # this rename are as close as the operating system allows (macOS has no "rename, never replace" call).
        if same:
            step = src.with_name(f".mdq-reader-rename-{os.getpid()}-{src.name}")
            os.rename(src, step)
            os.rename(step, dst)
        else:
            os.rename(src, dst)
        return
    try:
        os.link(src, dst)
    except FileExistsError:
        raise CopyError("MDQ_READER_NAME_TAKEN", f"there is already something called {dst.name} there",
                        status=409) from None
    except OSError:
        # a file system without hard links (some network or FAT disks): claim the name, then move over it
        try:
            fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raise CopyError("MDQ_READER_NAME_TAKEN", f"there is already something called {dst.name} there",
                            status=409) from None
        os.close(fd)
        os.replace(src, dst)
        return
    os.unlink(src)


NAMED_BY = ("file", "document")  # the key each store's JSON names its file with (versions, drafts: file; snapshots)
MAX_RETARGET_BYTES = 64 * 1024 * 1024  # a draft holds at most a few MiB; anything bigger is not ours to rewrite


def _retarget(place: Path, old: str, new: str) -> None:
    """Rewrite the JSON files at or under `place` that name `old` (or a path inside it) so they name `new`: every
    store checks that its file names the path it is kept for, and would call the moved data damaged otherwise.
    Only those string values change, in the text itself: numbers and layout stay exactly as written (R4.6)."""
    files = [place] if place.is_file() else [f for f in place.rglob("*.json") if f.is_file() and not f.is_symlink()]
    for f in files:
        try:
            if f.stat().st_size > MAX_RETARGET_BYTES:
                continue
            raw = f.read_text(encoding="utf-8")
            data = json.loads(raw, parse_float=Decimal)  # R4.6: no floats anywhere
        except (OSError, UnicodeDecodeError, ValueError):
            continue  # not readable JSON: the store will report it as damaged, as before
        if not isinstance(data, dict):
            continue
        targets = {key for key in NAMED_BY
                   if isinstance(data.get(key), str) and (data[key] == old or data[key].startswith(f"{old}/"))}
        if not targets:
            continue

        text = raw
        for key in targets:  # the key and its value exactly as the store wrote them (either escaping)
            named = data[key]
            renamed = json.dumps(new + named[len(old):], ensure_ascii=False)
            for ascii_only in (True, False):
                value = re.escape(json.dumps(named, ensure_ascii=ascii_only))
                written = re.compile(re.escape(json.dumps(key)) + r"(\s*:\s*)" + value)
                text = written.sub(lambda m, r=renamed, k=key: json.dumps(k) + m.group(1) + r, text)
        mode = f.stat().st_mode & 0o777
        fd, temp = tempfile.mkstemp(prefix=".retarget-", dir=f.parent)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(text.encode("utf-8"))
            os.chmod(temp, mode)
            os.replace(temp, f)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise


def _carry_reader_data(root: Path, old: str, new: str, kind: str) -> bool:
    """Move the reader's data about `old` to `new`. False if some of it had to stay (the place was taken)."""
    kept = True
    for store, suffix in READER_STORES:
        entries = [(f"{store}/{old}", f"{store}/{new}")]
        if kind == "file" and suffix:
            entries = [(f"{store}/{old}{suffix}", f"{store}/{new}{suffix}")]
        elif kind == "dir" and suffix:
            entries.append((f"{store}/{old}{suffix}", f"{store}/{new}{suffix}"))  # never expected; harmless
        for a, b in entries:
            src, dst = root / a, root / b
            if not src.exists() or src.is_symlink():
                continue
            if dst.exists():
                kept = False  # an old file of that name left its history here: keep both untouched
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)
            _retarget(dst, old, new)
    return kept


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def rename(root: Path, path: str, name: str, guard: AbstractContextManager | None = None) -> Moved:
    """Rename the file or folder `path` to `name` (in the same folder). `guard`: held while it moves (the version
    store's lock, so no save lands half-way)."""
    root = Path(root).resolve()
    with _lock, guard or nullcontext():
        src, kind = source_entry(root, path)
        name = _check_new_name(name, kind, src.name)
        dst = src.with_name(name)
        if dst == src:
            return Moved(_relative(root, src), kind)
        _move_entry(src, dst, kind)
        kept = _carry_reader_data(root, _relative(root, src), _relative(root, dst), kind)
        return Moved(_relative(root, dst), kind, kept)


def move(root: Path, path: str, folder: str, guard: AbstractContextManager | None = None) -> Moved:
    """Move the file or folder `path` into root-relative `folder` ("" = the top), keeping its name."""
    root = Path(root).resolve()
    with _lock, guard or nullcontext():
        src, kind = source_entry(root, path)
        parent = target_folder(root, folder)
        if kind == "dir" and (parent == src or parent.resolve().is_relative_to(src.resolve())):
            raise CopyError("MDQ_READER_BAD_FOLDER", "a folder cannot go inside itself", status=400)
        dst = parent / src.name
        if dst == src:
            return Moved(_relative(root, src), kind)
        _move_entry(src, dst, kind)
        kept = _carry_reader_data(root, _relative(root, src), _relative(root, dst), kind)
        return Moved(_relative(root, dst), kind, kept)


def _copy_name(name: str) -> str:
    """"notes.md" -> "notes copy.md" (the suffix kept, as Finder and VS Code do)."""
    dot = name.rfind(".")
    for compound in (".mdq.age", ".tar.gz", ".tar.bz2", ".tar.xz"):
        if name.lower().endswith(compound) and len(name) > len(compound):
            dot = len(name) - len(compound)
            break
    if dot <= 0:
        return f"{name} copy"
    return f"{name[:dot]} copy{name[dot:]}"


def duplicate(root: Path, path: str) -> Moved:
    """Copy the file or folder `path` beside itself as "name copy" ("name copy 2", ...). Symbolic links inside a
    copied folder are left out (they could point outside the root); the copy has no versions yet."""
    root = Path(root).resolve()
    src, kind = source_entry(root, path)
    for candidate in unique_names(_copy_name(src.name)):
        dst = src.with_name(candidate)
        if kind == "dir":
            try:
                dst.mkdir()
            except FileExistsError:
                continue
            try:
                shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True,
                                ignore=lambda folder, names: [n for n in names if (Path(folder) / n).is_symlink()])
            except BaseException:
                shutil.rmtree(dst, ignore_errors=True)
                raise
            return Moved(_relative(root, dst), kind)
        try:
            fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb") as out, open(src, "rb") as data:
                shutil.copyfileobj(data, out)
        except BaseException:
            dst.unlink(missing_ok=True)
            raise
        return Moved(_relative(root, dst), kind)
    raise CopyError("MDQ_READER_NAME_TAKEN", f"too many copies of {src.name} already", status=409)


def trash(root: Path, path: str, guard: AbstractContextManager | None = None,
          to_trash: Callable[[str], None] | None = None) -> Moved:
    """R20.7: move the file or folder `path` to the system Trash (Finder's on macOS; the freedesktop Trash on Linux).
    Never deletes for good: if the system has no Trash for it, CopyError and nothing changes. The reader's data
    (versions, drafts) is kept, so a file put back from the Trash still has its history. `to_trash` is for tests."""
    root = Path(root).resolve()
    if to_trash is None:
        from send2trash import send2trash as to_trash  # imported here: it loads the system's own Trash module
    with _lock, guard or nullcontext():
        src, kind = source_entry(root, path)
        try:
            to_trash(str(src))
        except OSError as e:  # send2trash's TrashPermissionError is an OSError too
            raise CopyError("MDQ_READER_NOT_TRASHED", f"could not move {src.name} to the Trash: {e}",
                            status=500) from None
        if src.exists() or src.is_symlink():
            raise CopyError("MDQ_READER_NOT_TRASHED", f"{src.name} is still there after moving it to the Trash",
                            status=500)
        return Moved(_relative(root, src), kind)
