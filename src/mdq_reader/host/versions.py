"""Versions of the files the reader writes (R12.1): the original is kept, every save is a new version.

Nothing in the reader writes a project file except through `VersionStore.save`, so no write can skip this:

- The first time a file is about to change, its bytes are copied to `original`, once. That copy is never
  rewritten or deleted (it is made read-only too).
- Every save is a numbered version (`v0001`, `v0002`, ...): a full copy of the bytes saved.
- If the file was changed by another program since the reader's last version, those bytes are kept as a version
  first ("changed outside the reader"), so a save never loses anything either.

Where (decision D5, DECISIONS.md R12 plan): beside the project, like the R5 snapshots, so the history travels with
the folder:

    .mdq-reader/versions/<file path>/original
    .mdq-reader/versions/<file path>/v0001
    .mdq-reader/versions/<file path>/index.json

    index.json: {"version": 1, "file": "notes/today.md",
                 "entries": [{"id": "original", "at": "2026-12-15T21:00:00Z", "size": 120, "sha256": "...",
                              "note": "before the first change"}, {"id": "v0001", ...}]}

A package (`.mdq`, `.mdq.age`) is one file, versioned as whole bytes: an encrypted package stays encrypted in its
versions. A member of a package is never written on its own.

Crash safety: every file is written to a temporary file, flushed to disk (fsync) and only then renamed over its
name. A rename is atomic: the name points to the old bytes or the new ones, never to half a file. The order is:
the new version's copy, then the file itself, then the index. A crash before the file's rename leaves the old
file and the old index (an unlisted copy may be left behind; it is not part of the history and is overwritten
later). A crash after it leaves the new file, which the next save records as "changed outside the reader".

The project is untrusted: the index is size-limited and shape-checked, every copy is checked against its SHA-256
when read, nothing is read or written through a symbolic link, and a damaged history is reported and never
"repaired" by rewriting it (saves are refused until someone moves it away).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path, PurePosixPath

from mdq_reader.host.project import SOURCE_SUFFIXES

__all__ = ["MAX_SAVE_BYTES", "ORIGINAL", "VERSIONS_DIR", "History", "Version", "VersionError", "VersionStore",
           "sha256", "versions_folder"]

VERSIONS_DIR = ".mdq-reader/versions"
ORIGINAL = "original"
MAX_SAVE_BYTES = 200 * 1024 * 1024  # as big as a package may be (R6)
MAX_INDEX_BYTES = 4 * 1024 * 1024
MAX_VERSIONS = 9999  # v0001 ... v9999
SAVE_TEMP_PREFIX = ".mdq-reader-save-"  # hidden: the Explorer never lists a half-written file
_ID = re.compile(r"v(\d{4})", re.ASCII)
_SHA = re.compile(r"[0-9a-f]{64}", re.ASCII)
_KEYS = {"id", "at", "size", "sha256", "note"}


class VersionError(Exception):
    """A save, read or restore the reader refuses. `status` is the HTTP status the API answers with; `current`
    is the file's hash now, for a 409 (the page loaded an older one)."""

    def __init__(self, code: str, message: str, status: int = 400, current: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.current = current


@dataclass(frozen=True)
class Version:
    id: str  # "original" or "v0001", ...
    at: str  # when it was written, `YYYY-MM-DDTHH:MM:SSZ`
    size: int
    sha256: str
    note: str = ""

    @property
    def number(self) -> int:
        """0 for the original, N for vNNNN."""
        return 0 if self.id == ORIGINAL else int(self.id[1:])

    @property
    def label(self) -> str:
        return "Original" if self.id == ORIGINAL else f"Version {self.number}"


@dataclass(frozen=True)
class History:
    path: str  # the file, root-relative
    versions: tuple[Version, ...] = ()  # oldest first: the original, then v0001, v0002, ...
    current: str | None = None  # SHA-256 of the file as it is now (None: it cannot be read)
    size: int | None = None
    problem: str | None = None  # the history cannot be used (damaged index, a symbolic link in the way)

    @property
    def changed_outside(self) -> bool:
        """The file differs from the reader's last version: another program changed it since."""
        return bool(self.versions) and self.current is not None and self.current != self.versions[-1].sha256


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def versions_folder(path: str) -> str:
    """The root-relative folder holding the versions of root-relative file `path`."""
    return f"{VERSIONS_DIR}/{path}"


def _clean(path: str) -> str:
    """`path` if it is a plain root-relative file path; VersionError otherwise."""
    if not isinstance(path, str) or not path or "\0" in path or "\\" in path:
        raise VersionError("MDQ_READER_NOT_FOUND", "no such file", status=404)
    p = PurePosixPath(path)
    if p.is_absolute() or any(part in ("", ".", "..") for part in path.split("/")):
        raise VersionError("MDQ_READER_OUTSIDE_ROOT", f"not a path in this project: {path}", status=404)
    if any(part.startswith(".") for part in p.parts):
        # .git, .mdq-reader (the versions themselves!), .mdq.yaml ...: the reader never writes those.
        raise VersionError("MDQ_READER_NOT_SAVED", f"hidden files are not written: {path}", status=403)
    return p.as_posix()


def _no_links(root: Path, rel: str) -> bool:
    """True if no existing component of `rel` under `root` is a symbolic link."""
    here = root
    for part in PurePosixPath(rel).parts:
        here = here / part
        if here.is_symlink():
            return False
        if not here.exists():
            return True
    return True


def _fsync_dir(folder: Path) -> None:
    """Make a rename in `folder` durable (POSIX). Not possible on Windows, where it is skipped."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_atomic(target: Path, data: bytes, mode: int, prefix: str) -> None:
    """Write `data` to `target`: temporary file, fsync, rename. Never leaves half a file at `target`."""
    fd, tmp = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)  # replaces a link AT the target itself; never writes through one
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    _fsync_dir(target.parent)


class VersionStore:
    """The version histories of the files under one root. `clock()` gives the time a version is written."""

    def __init__(self, root: str | os.PathLike[str], clock: Callable[[], str]):
        self.root = Path(root).resolve()
        self.clock = clock
        self._lock = threading.Lock()  # FastAPI runs requests on several threads: one save at a time

    # --- the file itself ----------------------------------------------------------------------------------------

    def target(self, path: str) -> Path:
        """The real file root-relative `path` names, if the reader may write it: a document or data file (or a whole
        package) under the root, reached without symbolic links, not hidden, not inside a package."""
        rel = _clean(path)
        if not rel.lower().endswith(SOURCE_SUFFIXES):
            raise VersionError("MDQ_READER_NOT_SAVED",
                               "only documents, packages, metadata and data files are written", status=403)
        if not _no_links(self.root, rel):
            raise VersionError("MDQ_READER_NOT_SAVED", f"{rel} goes through a symbolic link: not written", status=403)
        file = self.root / rel
        if not file.parent.is_dir():
            # A component is a file: this is a member of a package (R6), which is versioned whole.
            raise VersionError("MDQ_READER_NOT_SAVED",
                               "a file inside a package is not written on its own: the package is saved whole",
                               status=403)
        if not file.is_file():
            raise VersionError("MDQ_READER_NOT_FOUND", f"no such file: {rel}", status=404)
        if not file.resolve().is_relative_to(self.root):
            raise VersionError("MDQ_READER_OUTSIDE_ROOT", f"not a file of this project: {rel}", status=404)
        return file

    def _read_current(self, file: Path) -> bytes:
        with open(file, "rb") as f:
            data = f.read(MAX_SAVE_BYTES + 1)
        if len(data) > MAX_SAVE_BYTES:
            raise VersionError("MDQ_READER_TOO_BIG", f"bigger than {MAX_SAVE_BYTES // (1024 * 1024)} MiB", status=413)
        return data

    def current(self, path: str) -> bytes:
        """The bytes of `path` as it is now (VersionError if the reader may not write it)."""
        return self._read_current(self.target(path))

    def fingerprint(self, path: str) -> str | None:
        """The SHA-256 of `path` as it is now, if the reader may write it (None otherwise)."""
        try:
            return sha256(self._read_current(self.target(path)))
        except (OSError, VersionError):
            return None

    # --- the history --------------------------------------------------------------------------------------------

    def _folder(self, rel: str) -> Path:
        folder_rel = versions_folder(rel)
        if not _no_links(self.root, folder_rel):
            raise VersionError("MDQ_READER_BAD_VERSIONS",
                               f"{folder_rel} goes through a symbolic link: the history is not used", status=409)
        return self.root / folder_rel

    def _load(self, rel: str) -> list[Version]:
        """The versions listed in `rel`'s index, oldest first ([] if it has none). VersionError if damaged."""
        index = self._folder(rel) / "index.json"
        if not index.exists():
            return []
        damaged = f"the version history of {rel} is damaged; nothing was changed (move {versions_folder(rel)} away " \
                  f"to start a new one)"
        try:
            if index.is_symlink() or not index.is_file() or index.stat().st_size > MAX_INDEX_BYTES:
                raise ValueError("not a plain file of a sensible size")
            data = json.loads(index.read_text(encoding="utf-8"), parse_float=Decimal)  # no float, ever (R4.6)
            if not isinstance(data, dict) or set(data) != {"version", "file", "entries"}:
                raise ValueError("wrong keys")
            if data["version"] != 1 or data["file"] != rel or not isinstance(data["entries"], list):
                raise ValueError("wrong version or file")
            out: list[Version] = []
            for i, e in enumerate(data["entries"]):
                if not isinstance(e, dict) or set(e) != _KEYS:
                    raise ValueError("an entry has the wrong keys")
                vid, at, size, sha, note = e["id"], e["at"], e["size"], e["sha256"], e["note"]
                if not (isinstance(at, str) and isinstance(note, str) and isinstance(sha, str) and _SHA.fullmatch(sha)
                        and isinstance(size, int) and not isinstance(size, bool) and size >= 0):
                    raise ValueError("an entry has a wrong value")
                if (vid == ORIGINAL) != (i == 0) or (vid != ORIGINAL and not (isinstance(vid, str)
                                                                              and _ID.fullmatch(vid))):
                    raise ValueError("the original must come first, then v0001...")
                version = Version(vid, at, size, sha, note[:500])
                if out and version.number <= out[-1].number:
                    raise ValueError("versions out of order")
                out.append(version)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            raise VersionError("MDQ_READER_BAD_VERSIONS", f"{damaged}: {e}", status=409) from None
        return out

    def _store(self, rel: str, versions: list[Version]) -> None:
        data = {"version": 1, "file": rel,
                "entries": [{"id": v.id, "at": v.at, "size": v.size, "sha256": v.sha256, "note": v.note}
                            for v in versions]}
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        _write_atomic(self._folder(rel) / "index.json", text.encode("utf-8"), 0o644, "index.")

    def history(self, path: str) -> History:
        """The versions of `path`, oldest first, and the hash of the file now. Problems are data, not errors."""
        rel = _clean(path)
        file = self.target(rel)
        try:
            current = self._read_current(file)
        except (OSError, VersionError):
            current = None
        try:
            versions = tuple(self._load(rel))
        except VersionError as e:
            return History(rel, (), None if current is None else sha256(current),
                           None if current is None else len(current), str(e))
        return History(rel, versions, None if current is None else sha256(current),
                       None if current is None else len(current))

    def read(self, path: str, vid: str) -> bytes:
        """The bytes of version `vid` of `path`, checked against the index's SHA-256."""
        rel = _clean(path)
        version = next((v for v in self._load(rel) if v.id == vid), None)
        if version is None:
            raise VersionError("MDQ_READER_NO_VERSION", f"{rel} has no version {vid!r}", status=404)
        copy = self._folder(rel) / vid
        try:
            if copy.is_symlink():
                raise OSError("a symbolic link")
            with open(copy, "rb") as f:
                data = f.read(MAX_SAVE_BYTES + 1)
        except OSError as e:
            raise VersionError("MDQ_READER_BAD_VERSIONS", f"{version.label} of {rel} cannot be read: {e}",
                               status=409) from None
        if sha256(data) != version.sha256:
            raise VersionError("MDQ_READER_BAD_VERSIONS",
                               f"{version.label} of {rel} has been changed since it was written: not used", status=409)
        return data

    # --- writing ------------------------------------------------------------------------------------------------

    def _add(self, rel: str, folder: Path, versions: list[Version], vid: str, data: bytes, note: str) -> Version:
        """Write the copy `vid` and list it. The copy is read-only: nothing in the reader writes it again."""
        version = Version(vid, self.clock(), len(data), sha256(data), note)
        _write_atomic(folder / vid, data, 0o444, f".{vid}.")
        versions.append(version)
        self._store(rel, versions)
        return version

    def save(self, path: str, data: bytes, *, base: str | None, note: str = "") -> Version:
        """Write `data` as the new content of `path` and record it as a new version.

        `base`: the SHA-256 of the file as the page loaded it. If the file has changed since (another program, or
        another window), nothing is written: VersionError 409 with the hash it has now. None skips the check (only
        for callers that just read the file themselves).
        """
        if len(data) > MAX_SAVE_BYTES:
            raise VersionError("MDQ_READER_TOO_BIG", f"bigger than {MAX_SAVE_BYTES // (1024 * 1024)} MiB", status=413)
        rel = _clean(path)
        with self._lock:
            file = self.target(rel)
            current = self._read_current(file)
            now = sha256(current)
            if base is not None and base != now:
                raise VersionError("MDQ_READER_CHANGED_ON_DISK",
                                   f"{rel} has changed on disk since it was opened: nothing was written",
                                   status=409, current=now)
            versions = self._load(rel)  # a damaged history refuses the save: it is never rewritten
            folder = self._folder(rel)
            folder.mkdir(parents=True, exist_ok=True)
            if not _no_links(self.root, versions_folder(rel)):  # made by someone else in between
                raise VersionError("MDQ_READER_BAD_VERSIONS", "a symbolic link appeared in the history's path",
                                   status=409)
            if not versions:
                # The first change: keep the original. If a crashed save already copied it, that copy is kept.
                kept = folder / ORIGINAL
                if kept.is_file() and not kept.is_symlink():
                    old = kept.read_bytes()
                    versions.append(Version(ORIGINAL, self.clock(), len(old), sha256(old), "before the first change"))
                    self._store(rel, versions)
                else:
                    self._add(rel, folder, versions, ORIGINAL, current, "before the first change")
            elif versions[-1].sha256 != now:
                # Changed by another program since the reader's last version: keep those bytes too.
                self._add(rel, folder, versions, self._next(versions), current, "changed outside the reader")
            vid = self._next(versions)
            new = Version(vid, self.clock(), len(data), sha256(data), note[:500])
            _write_atomic(folder / vid, data, 0o444, f".{vid}.")
            # The file itself, keeping its permissions. Its temporary file sits beside it (same file system, so
            # the rename is atomic) under a hidden name.
            _write_atomic(file, data, file.stat().st_mode & 0o7777, SAVE_TEMP_PREFIX)
            versions.append(new)
            self._store(rel, versions)
            return new

    def restore(self, path: str, vid: str, *, base: str | None) -> Version:
        """Write version `vid` (the original included) back as a NEW version. Nothing is deleted or rewritten."""
        rel = _clean(path)
        data = self.read(rel, vid)
        label = "the original" if vid == ORIGINAL else f"version {int(vid[1:])}"
        return self.save(rel, data, base=base, note=f"restored from {label}")

    @staticmethod
    def _next(versions: list[Version]) -> str:
        number = versions[-1].number + 1 if versions else 1
        if number > MAX_VERSIONS:
            raise VersionError("MDQ_READER_TOO_MANY_VERSIONS", f"more than {MAX_VERSIONS} versions", status=409)
        return f"v{number:04d}"
