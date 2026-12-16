"""Fingerprints of project files (R13.4), so the page can tell when a file changed on disk.

The page asks every second or two for the files the shown document was compiled from (and the file in the
editor). Each answer is the file's SHA-256 (the same hash a save sends back), or None when it is missing or not a
file of this project. A member of a package answers with its package's hash: the package is the file on disk.

Hashing is only redone when the file's size, modification time or inode changed, so asking often is cheap, even
for a large package. Read-only: nothing here writes, and nothing outside the root (or under `.mdq-reader/`, the
reader's own folder) is ever answered.
"""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

from mdq_reader.host.packages import PackageStore

__all__ = ["MAX_HASH_BYTES", "Fingerprints"]

MAX_HASH_BYTES = 200 * 1024 * 1024  # as big as a package may be (R6)
_CHUNK = 1024 * 1024


def _clean(rel: str) -> str | None:
    """`rel` as a `/`-separated root-relative path with no `.` parts, or None if it is absolute or has `..`."""
    if not isinstance(rel, str) or "\0" in rel or "\\" in rel or rel.startswith("/"):
        return None
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or parts[0] == ".mdq-reader":
        return None
    return "/".join(parts)


class Fingerprints:
    def __init__(self, store: PackageStore) -> None:
        self.store = store
        self.root = Path(store.root).resolve()
        self._cache: dict[str, tuple[tuple[int, int, int], str]] = {}
        self._lock = threading.Lock()

    def of(self, path: str) -> str | None:
        """The SHA-256 of the file `path` is in now, or None (missing, too big, not a file of this project)."""
        rel = _clean(path)
        if rel is None:
            return None
        package = self.store.locate(rel).package
        if package is not None:
            rel = package
        file = self.root / rel
        try:
            real = file.resolve()
            if not real.is_relative_to(self.root):
                return None
            st = os.stat(real)
        except (OSError, RuntimeError):
            return None
        if not os.path.isfile(real) or st.st_size > MAX_HASH_BYTES:
            return None
        key = (st.st_size, st.st_mtime_ns, st.st_ino)
        with self._lock:
            hit = self._cache.get(rel)
        if hit is not None and hit[0] == key:
            return hit[1]
        digest = hashlib.sha256()
        try:
            with open(real, "rb") as f:
                while chunk := f.read(_CHUNK):
                    digest.update(chunk)
        except OSError:
            return None
        sha = digest.hexdigest()
        with self._lock:
            self._cache[rel] = (key, sha)
        return sha
