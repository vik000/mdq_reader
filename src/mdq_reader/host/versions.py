"""Versions of the files the reader writes (R12.1): the original is kept, every save is a new version.

Nothing in the reader writes a project file except through `VersionStore.save` (or, for a package that keeps its
own history inside it, `VersionStore.write`, R14), so no write can skip this:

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

R12.8 (Victor: full copies bloat the history): only the original, the latest version and every CHECKPOINT-th
version are kept whole. Every other version is stored as a diff (`v0003.diff`): the lines that turn the NEXT
version back into it. Reading one walks back from the nearest whole copy after it, and the result is checked
against its SHA-256, so a damaged diff is reported, never shown, and only spoils the versions behind it up to the
previous whole copy. A package (binary, often encrypted) is always kept whole: a line diff would not shrink it.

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

import difflib
import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path, PurePosixPath

from mdq_reader.host.project import SOURCE_SUFFIXES

__all__ = ["CHECKPOINT", "MAX_SAVE_BYTES", "ORIGINAL", "VERSIONS_DIR", "History", "Version", "VersionError",
           "VersionStore", "apply_patch", "check_entries", "make_patch", "next_id", "sha256",
           "versions_folder"]

VERSIONS_DIR = ".mdq-reader/versions"
ORIGINAL = "original"
MAX_SAVE_BYTES = 200 * 1024 * 1024  # as big as a package may be (R6)
MAX_INDEX_BYTES = 4 * 1024 * 1024
MAX_VERSIONS = 9999  # v0001 ... v9999
SAVE_TEMP_PREFIX = ".mdq-reader-save-"  # hidden: the Explorer never lists a half-written file
_ID = re.compile(r"v(\d{4})", re.ASCII)
_SHA = re.compile(r"[0-9a-f]{64}", re.ASCII)
_KEYS = {"id", "at", "size", "sha256", "note"}
CHECKPOINT = 20  # v0020, v0040, ... stay whole, so a chain of diffs is at most 19 long (R12.8)
MAX_PATCH_BYTES = MAX_INDEX_BYTES * 16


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
    stored: str = "full"  # R12.8: "full" (a whole copy, `vNNNN`) or "diff" (`vNNNN.diff`, from the next version)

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


def check_entries(entries: object, extra: frozenset[str] = frozenset()) -> list[Version]:
    """The versions listed by `entries` (an index's "entries"), oldest first. ValueError if they are malformed:
    wrong keys (an entry may also have keys from `extra`, which the caller checks), wrong values, the original not
    first, numbers out of order, or a diff where a whole copy must be (R12.8). Used by the project's history (R12)
    and by the history inside a package (R14)."""
    if not isinstance(entries, list):
        raise ValueError("no list of entries")  # noqa: TRY004 (damaged data, not a programming error)
    out: list[Version] = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or not (_KEYS <= set(e) <= _KEYS | {"stored"} | extra):
            raise ValueError("an entry has the wrong keys")
        vid, at, size, sha, note = e["id"], e["at"], e["size"], e["sha256"], e["note"]
        stored = e.get("stored", "full")
        if stored not in ("full", "diff") or (stored == "diff" and (vid == ORIGINAL or i == len(entries) - 1)):
            raise ValueError("only versions between the original and the latest can be diffs")
        if not (isinstance(at, str) and isinstance(note, str) and isinstance(sha, str) and _SHA.fullmatch(sha)
                and isinstance(size, int) and not isinstance(size, bool) and size >= 0):
            raise ValueError("an entry has a wrong value")
        if (vid == ORIGINAL) != (i == 0) or (vid != ORIGINAL and not (isinstance(vid, str) and _ID.fullmatch(vid))):
            raise ValueError("the original must come first, then v0001...")
        version = Version(vid, at, size, sha, note[:500], stored)
        if out and version.number <= out[-1].number:
            raise ValueError("versions out of order")
        out.append(version)
    return out


def next_id(versions: list[Version]) -> str:
    """The id of the version after `versions` (`v0001` after the original alone)."""
    number = versions[-1].number + 1 if versions else 1
    if number > MAX_VERSIONS:
        raise VersionError("MDQ_READER_TOO_MANY_VERSIONS", f"more than {MAX_VERSIONS} versions", status=409)
    return f"v{number:04d}"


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


# --- R12.8 diffs ----------------------------------------------------------------------------------------------
# A diff is JSON: {"version": 1, "base": "<sha256 of the version it applies to>",
#                  "ops": [["=", start, end] | ["+", [line, ...]], ...]}
# Applied to the next version's lines (split keeping their line endings, so the bytes come back exactly): "="
# copies lines start..end of it, "+" adds lines it does not have. Anything not copied is left out.


def _text_lines(data: bytes) -> list[str] | None:
    try:
        return data.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return None  # not text (a package, an encrypted file): kept whole


def make_patch(base: bytes, target: bytes) -> bytes | None:
    """A diff that turns `base` into `target`, or None if either is not UTF-8 text or the diff would not be
    smaller than `target` itself."""
    a, b = _text_lines(base), _text_lines(target)
    if a is None or b is None:
        return None
    ops: list[list[object]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            ops.append(["=", i1, i2])
        elif tag in ("replace", "insert"):
            ops.append(["+", b[j1:j2]])
    patch = json.dumps({"version": 1, "base": sha256(base), "ops": ops}, ensure_ascii=False,
                       separators=(",", ":")).encode("utf-8")
    return patch if len(patch) < len(target) else None


def apply_patch(base: bytes, patch: bytes) -> bytes:
    """`base` changed by `patch` (from make_patch). ValueError if the patch is malformed or not for `base`."""
    if len(patch) > MAX_PATCH_BYTES:
        raise ValueError("diff too big")
    data = json.loads(patch.decode("utf-8"), parse_float=Decimal)  # no float, ever (R4.6)
    if not isinstance(data, dict) or set(data) != {"version", "base", "ops"} or data["version"] != 1:
        raise ValueError("not a version diff")
    if data["base"] != sha256(base):
        raise ValueError("the diff is not for this version")
    lines = _text_lines(base)
    if lines is None or not isinstance(data["ops"], list):
        raise ValueError("not a text diff")
    out: list[str] = []
    for op in data["ops"]:
        if (isinstance(op, list) and len(op) == 3 and op[0] == "=" and all(type(x) is int for x in op[1:])
                and 0 <= op[1] <= op[2] <= len(lines)):
            out.extend(lines[op[1]:op[2]])
        elif (isinstance(op, list) and len(op) == 2 and op[0] == "+" and isinstance(op[1], list)
              and all(isinstance(x, str) for x in op[1])):
            out.extend(op[1])
        else:
            raise ValueError("a diff step is malformed")
    return "".join(out).encode("utf-8")


class VersionStore:
    """The version histories of the files under one root. `clock()` gives the time a version is written."""

    def __init__(self, root: str | os.PathLike[str], clock: Callable[[], str]):
        self.root = Path(root).resolve()
        self.clock = clock
        self._lock = threading.Lock()  # FastAPI runs requests on several threads: one save at a time
        self.lock = self._lock  # R20.5: renames and moves hold it too, so no save lands half-way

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
            out = check_entries(data["entries"])
        except (OSError, UnicodeDecodeError, ValueError) as e:
            raise VersionError("MDQ_READER_BAD_VERSIONS", f"{damaged}: {e}", status=409) from None
        return out

    def _store(self, rel: str, versions: list[Version]) -> None:
        data = {"version": 1, "file": rel,
                "entries": [{"id": v.id, "at": v.at, "size": v.size, "sha256": v.sha256, "note": v.note,
                             "stored": v.stored} for v in versions]}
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
        """The bytes of version `vid` of `path`, checked against the index's SHA-256. A version stored as a diff is
        rebuilt from the nearest whole copy after it (R12.8), each step checked."""
        rel = _clean(path)
        versions = self._load(rel)
        at = next((i for i, v in enumerate(versions) if v.id == vid), None)
        if at is None:
            raise VersionError("MDQ_READER_NO_VERSION", f"{rel} has no version {vid!r}", status=404)
        # Walk forward to the first whole copy, then back, applying each diff.
        end = at
        while versions[end].stored == "diff":
            end += 1  # the index guarantees the latest version is whole
        data = self._copy(rel, versions[end], versions[end].id)
        for i in range(end - 1, at - 1, -1):
            v = versions[i]
            patch = self._copy(rel, v, v.id + ".diff", check=False)
            try:
                data = apply_patch(data, patch)
            except (ValueError, UnicodeDecodeError) as e:
                raise VersionError("MDQ_READER_BAD_VERSIONS", f"{v.label} of {rel} cannot be rebuilt: {e}",
                                   status=409) from None
            if sha256(data) != v.sha256:
                raise VersionError("MDQ_READER_BAD_VERSIONS",
                                   f"{v.label} of {rel} has been changed since it was written: not used", status=409)
        return data

    def _copy(self, rel: str, version: Version, name: str, check: bool = True) -> bytes:
        """The bytes of the file `name` in `rel`'s history (a whole copy, checked; or a diff, unchecked)."""
        copy = self._folder(rel) / name
        try:
            if copy.is_symlink():
                raise OSError("a symbolic link")
            with open(copy, "rb") as f:
                data = f.read(MAX_SAVE_BYTES + 1)
        except OSError as e:
            raise VersionError("MDQ_READER_BAD_VERSIONS", f"{version.label} of {rel} cannot be read: {e}",
                               status=409) from None
        if check and sha256(data) != version.sha256:
            raise VersionError("MDQ_READER_BAD_VERSIONS",
                               f"{version.label} of {rel} has been changed since it was written: not used", status=409)
        return data

    # --- writing ------------------------------------------------------------------------------------------------

    def _add(self, rel: str, folder: Path, versions: list[Version], vid: str, data: bytes, note: str,
             before_listing=None) -> Version:
        """Write the whole copy `vid` and list it (read-only: nothing in the reader writes it again).
        `before_listing` runs between the copy and the index (the save writes the file itself there).
        R12.8: the version that was the latest becomes a diff from this one, unless it must stay whole."""
        version = Version(vid, self.clock(), len(data), sha256(data), note)
        _write_atomic(folder / vid, data, 0o444, f".{vid}.")
        if before_listing is not None:
            before_listing()
        previous = versions[-1] if versions else None
        versions.append(version)
        whole = None
        if previous is not None and previous.id != ORIGINAL and previous.stored == "full" \
                and previous.number % CHECKPOINT != 0:
            try:
                old = self._copy(rel, previous, previous.id)
            except VersionError:
                old = None  # a damaged copy is left as it is (and reported when read)
            patch = None if old is None else make_patch(data, old)
            if patch is not None:
                _write_atomic(folder / f"{previous.id}.diff", patch, 0o444, f".{previous.id}.diff.")
                versions[-2] = replace(previous, stored="diff")
                whole = folder / previous.id
        self._store(rel, versions)
        if whole is not None:
            # The diff is written and listed: the whole copy is no longer used. A crash before this line only
            # leaves an unused file behind.
            whole.unlink(missing_ok=True)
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
                self._keep_original(rel, folder, versions, current)
            elif versions[-1].sha256 != now:
                # Changed by another program since the reader's last version: keep those bytes too.
                self._add(rel, folder, versions, self._next(versions), current, "changed outside the reader")
            # The new version's copy, then the file itself (keeping its permissions; its temporary file sits
            # beside it, same file system, so the rename is atomic), then the index.
            return self._add(rel, folder, versions, self._next(versions), data, note[:500], before_listing=lambda:
                             _write_atomic(file, data, file.stat().st_mode & 0o7777, SAVE_TEMP_PREFIX))

    def _keep_original(self, rel: str, folder: Path, versions: list[Version], current: bytes) -> None:
        """The first change: keep the original. If a crashed save already copied it, that copy is kept."""
        kept = folder / ORIGINAL
        if kept.is_file() and not kept.is_symlink():
            old = kept.read_bytes()
            versions.append(Version(ORIGINAL, self.clock(), len(old), sha256(old), "before the first change"))
            self._store(rel, versions)
        else:
            self._add(rel, folder, versions, ORIGINAL, current, "before the first change")

    def write(self, path: str, data: bytes, *, base: str) -> str:
        """R14: write `data` as the new content of `path` WITHOUT adding a version to the project's history: for a
        package, which keeps its own history inside it. The first change still keeps the original here (the R12
        guarantee: the reader never loses what it found); later writes add nothing. Same checks as `save` (409 if
        the file changed since `base`), same crash safety. Returns the new SHA-256."""
        if len(data) > MAX_SAVE_BYTES:
            raise VersionError("MDQ_READER_TOO_BIG", f"bigger than {MAX_SAVE_BYTES // (1024 * 1024)} MiB", status=413)
        rel = _clean(path)
        with self._lock:
            file = self.target(rel)
            current = self._read_current(file)
            now = sha256(current)
            if base != now:
                raise VersionError("MDQ_READER_CHANGED_ON_DISK",
                                   f"{rel} has changed on disk since it was opened: nothing was written",
                                   status=409, current=now)
            versions = self._load(rel)
            if not versions:
                folder = self._folder(rel)
                folder.mkdir(parents=True, exist_ok=True)
                if not _no_links(self.root, versions_folder(rel)):
                    raise VersionError("MDQ_READER_BAD_VERSIONS", "a symbolic link appeared in the history's path",
                                       status=409)
                self._keep_original(rel, folder, versions, current)
            _write_atomic(file, data, file.stat().st_mode & 0o7777, SAVE_TEMP_PREFIX)
        return sha256(data)

    def restore(self, path: str, vid: str, *, base: str | None) -> Version:
        """Write version `vid` (the original included) back as a NEW version. Nothing is deleted or rewritten."""
        rel = _clean(path)
        data = self.read(rel, vid)
        label = "the original" if vid == ORIGINAL else f"version {int(vid[1:])}"
        return self.save(rel, data, base=base, note=f"restored from {label}")

    @staticmethod
    def _next(versions: list[Version]) -> str:
        return next_id(versions)
