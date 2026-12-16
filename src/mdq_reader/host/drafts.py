"""Drafts (R13.3): the editor's unsaved text, kept so a crash or a closed window loses nothing.

A draft is not a save. It never touches the file or its versions; it sits beside the project, like the versions:

    .mdq-reader/drafts/<file path>.json
    {"version": 1, "file": "notes/today.md", "base": "<sha256 of the file the text was edited from>",
     "at": "2026-12-15T21:00:00Z", "text": "..."}

`base` lets the page say "the file changed since" when it offers a draft back. A draft is kept only for a file the
reader may save (VersionStore.target): a document or data file of its own, not hidden, or a member of a package
(R13.7). R14.4: a member of an ENCRYPTED package keeps its draft in memory only (on disk it would be plaintext).

The project is untrusted: a draft file is size-limited and shape-checked, and one that is damaged is ignored
(reported as no draft) and replaced by the next draft written; nothing is read or written through a symbolic link.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from mdq_reader.host.package_writer import is_encrypted
from mdq_reader.host.versions import VersionError, VersionStore, _no_links, _write_atomic

__all__ = ["DRAFTS_DIR", "MAX_DRAFT_CHARS", "Draft", "DraftStore"]

DRAFTS_DIR = ".mdq-reader/drafts"
MAX_DRAFT_CHARS = 4 * 1024 * 1024  # as long as a live-preview draft may be (R13.2)
MAX_DRAFT_BYTES = MAX_DRAFT_CHARS * 4 + 4096  # UTF-8 is at most 4 bytes a character, plus the JSON around it
_KEYS = {"version", "file", "base", "at", "text"}


@dataclass(frozen=True)
class Draft:
    path: str
    base: str  # the SHA-256 of the file the text was edited from
    at: str  # when it was written, `YYYY-MM-DDTHH:MM:SSZ`
    text: str


class DraftStore:
    def __init__(self, versions: VersionStore, clock: Callable[[], str],
                 locate: Callable[[str], object] | None = None):
        self.versions = versions
        self.root = versions.root
        self.clock = clock
        self.locate = locate  # R13.7: PackageStore.locate, so a package member can have a draft too
        # R14.4: drafts of members of an ENCRYPTED package stay in memory: on disk they would be plaintext
        self._secret: dict[str, Draft] = {}
        self._lock = threading.Lock()

    def _in_memory(self, rel: str) -> bool:
        """True if `rel` (a draft's file) is a member of an encrypted package."""
        where = self.locate(rel) if self.locate is not None else None
        package = getattr(where, "package", None) if where else None
        if package is None or not getattr(where, "member", ""):
            return False
        try:
            with open(self.root / package, "rb") as f:
                return is_encrypted(f.read(64))
        except OSError:
            return True  # cannot tell: never write it

    def _file(self, path: str) -> tuple[str, Path]:
        """The draft file for `path` (VersionError if the reader may not save `path`)."""
        where = self.locate(path) if self.locate is not None else None
        package, member = (getattr(where, "package", None), getattr(where, "member", "")) if where else (None, "")
        if package is not None and member:
            # R13.7: a member is saved in its package: the package must be one the reader may save
            file = self.versions.target(package)
            parts = member.split("/")
            if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
                raise VersionError("MDQ_READER_NOT_SAVED", f"not a member the reader saves: {path}", status=403)
            rel = f"{file.relative_to(self.root).as_posix()}/{member}"
        else:
            file = self.versions.target(path)  # same rules as a save
            rel = file.relative_to(self.root).as_posix()
        draft_rel = f"{DRAFTS_DIR}/{rel}.json"
        if not _no_links(self.root, draft_rel):
            raise VersionError("MDQ_READER_NOT_SAVED", f"{draft_rel} goes through a symbolic link", status=403)
        return rel, self.root / draft_rel

    def get(self, path: str) -> Draft | None:
        """The draft kept for `path`, or None (none, or a damaged one, which is ignored)."""
        rel, file = self._file(path)
        if self._in_memory(rel):
            with self._lock:
                return self._secret.get(rel)
        try:
            with open(file, "rb") as f:
                data = f.read(MAX_DRAFT_BYTES + 1)
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None
        if len(data) > MAX_DRAFT_BYTES:
            return None
        try:
            item = json.loads(data.decode("utf-8"), parse_float=Decimal)
        except (UnicodeDecodeError, ValueError):
            return None
        if (not isinstance(item, dict) or set(item) != _KEYS or item["version"] != 1 or item["file"] != rel
                or not all(isinstance(item[k], str) for k in ("base", "at", "text"))
                or len(item["text"]) > MAX_DRAFT_CHARS):
            return None
        return Draft(rel, item["base"], item["at"], item["text"])

    def put(self, path: str, text: str, base: str) -> Draft:
        """Keep `text` as the draft of `path`, edited from the file whose hash is `base`."""
        if len(text) > MAX_DRAFT_CHARS:
            raise VersionError("MDQ_READER_TOO_BIG", "the draft is too long to keep", status=413)
        rel, file = self._file(path)
        draft = Draft(rel, base, self.clock(), text)
        if self._in_memory(rel):
            with self._lock:
                self._secret[rel] = draft
            return draft
        file.parent.mkdir(parents=True, exist_ok=True)
        body = {"version": 1, "file": rel, "base": base, "at": draft.at, "text": text}
        _write_atomic(file, json.dumps(body, ensure_ascii=False).encode("utf-8"), 0o600, ".draft-")
        return draft

    def delete(self, path: str) -> bool:
        """Forget the draft of `path`; True if there was one."""
        rel, file = self._file(path)
        if self._in_memory(rel):
            with self._lock:
                return self._secret.pop(rel, None) is not None
        try:
            os.unlink(file)
        except FileNotFoundError:
            return False
        return True
