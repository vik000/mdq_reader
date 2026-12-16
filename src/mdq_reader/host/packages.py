"""Packages in a project (R6): which paths are inside a `.mdq` package, and the opened packages.

A package is one file, so a document inside it is addressed through it, like a folder:

    report.mdq                   the package: opens its entrypoint
    report.mdq/sections/costs.md a member document
    report.mdq/assets/chart.png  a member image

`locate` finds the package part of such a path; `PackageStore.open` opens it with mdq (host/mdq_adapter.py), which
checks the whole archive first. An opened package is kept in memory while its file is unchanged, so following links
between members does not unzip it again.

Which files are packages: every `*.mdq.age` (whole-package `age` encryption), and every `*.mdq` whose first bytes are
a ZIP or `age` header. A `.mdq` holding Markdown text stays an ordinary document, as in R1-R5 (DECISIONS.md, R6.1).
"""
from __future__ import annotations

import os
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from mdq_reader.host.diagnostics import Diagnostic
from mdq_reader.host.mdq_adapter import (
    ENCRYPTED_HINT,
    KEY_REJECTED_HINT,
    Outcome,
    Package,
    compile_file,
    open_package,
)
from mdq_reader.host.package_writer import READER_DIR

__all__ = ["MAX_PACKAGE_BYTES", "MAX_PASSPHRASE", "PACKAGE_SUFFIXES", "BadKey", "Credential", "Located", "MemberInfo",
           "PackageStore", "PackageView", "compile_document", "is_package_file", "looks_like_package",
           "package_view", "parse_identities"]

PACKAGE_SUFFIXES = (".mdq", ".mdq.age")
ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")  # a local file header, or the end record of an empty archive
AGE_MAGIC = (b"age-encryption.org/", b"-----BEGIN AGE ENCRYPTED FILE-----")
MAX_PACKAGE_BYTES = 256 * 1024 * 1024  # read into memory whole; mdq limits what it expands to
CACHE_SIZE = 8
MAX_PASSPHRASE = 1024
MAX_IDENTITY_TEXT = 64 * 1024
# An age X25519 identity: "AGE-SECRET-KEY-1" then bech32 data (upper case).
_IDENTITY = re.compile(r"AGE-SECRET-KEY-1[02-9AC-HJ-NP-Z]{20,200}", re.ASCII)


def looks_like_package(name: str, head: bytes) -> bool:
    """True if a file called `name` whose first bytes are `head` is a package."""
    lower = name.lower()
    if lower.endswith(".mdq.age"):
        return True
    return lower.endswith(".mdq") and head.startswith(ZIP_MAGIC + AGE_MAGIC)


def is_package_file(file: Path) -> bool:
    """True if `file` (a path on disk) is a package. Unreadable files are not."""
    if not file.name.lower().endswith(PACKAGE_SUFFIXES):
        return False
    try:
        with open(file, "rb") as f:
            head = f.read(64)
    except OSError:
        return False
    return looks_like_package(file.name, head)


@dataclass(frozen=True)
class Located:
    """Where a root-relative path is: in the folder (`package` None), or `member` of the package file `package`
    ("" = the package itself)."""

    package: str | None
    member: str = ""


@dataclass(frozen=True)
class Credential:
    """What unlocks an encrypted package (R6.4): a passphrase, or age identities. Kept in memory only."""

    passphrase: str | None = None
    identities: tuple[str, ...] = ()

    def __repr__(self) -> str:  # never print a key, even in a traceback
        return f"Credential(passphrase={'***' if self.passphrase else None}, identities={len(self.identities)})"

    @property
    def kind(self) -> str:
        return "passphrase" if self.passphrase is not None else "identity"


class BadKey(ValueError):
    """What the user typed is not a usable key (not checked against any package yet)."""


def parse_identities(text: str) -> tuple[str, ...]:
    """The age identities in `text`, written like an age identity file: one `AGE-SECRET-KEY-1...` per line, blank
    lines and `#` comments allowed. Raises BadKey (with a message for the page) for anything else."""
    if len(text) > MAX_IDENTITY_TEXT:
        raise BadKey("the identity text is too long")
    out = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if not _IDENTITY.fullmatch(line):
            raise BadKey(f"line {number} is not an age identity (AGE-SECRET-KEY-1...)")
        out.append(line)
    if not out:
        raise BadKey("no age identity (AGE-SECRET-KEY-1...) was given")
    return tuple(dict.fromkeys(out))


class PackageStore:
    """The packages under one root, opened on demand and kept while unchanged (at most CACHE_SIZE)."""

    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root).resolve()
        self._cache: OrderedDict[tuple, Package] = OrderedDict()
        self._lock = threading.Lock()  # FastAPI runs requests on several threads
        # R6.4: keys the user gave, by the package's real path. In memory only: never written, logged or sent back.
        self._keys: dict[str, Credential] = {}

    def locate(self, path: str) -> Located:
        """The package `path` is in, if any: the first component (from the left) that is a package file under the
        root. Paths that leave the root are never packages (mdq then reports them as it always has)."""
        parts = PurePosixPath(path.strip("/")).parts if path else ()
        if ".." in parts:
            return Located(None)
        here = self.root
        for i, part in enumerate(parts):
            here = here / part
            if part.lower().endswith(PACKAGE_SUFFIXES) and not here.is_dir():
                real = here.resolve()
                if real.is_relative_to(self.root) and real.is_file() and is_package_file(real):
                    return Located("/".join(parts[: i + 1]), "/".join(parts[i + 1:]))
                return Located(None)
            if not here.is_dir():
                return Located(None)
        return Located(None)

    def credential(self, package: str) -> Credential | None:
        """The key the user gave for `package` (R6.4). None: no key."""
        with self._lock:
            return self._keys.get(str((self.root / package).resolve()))

    def unlock(self, package: str, credential: Credential) -> Package | Diagnostic:
        """Try `credential` on the encrypted `package`; keep it (in memory) only if mdq accepts it. A package that is
        not encrypted needs no key, and the key is not kept."""
        real = str((self.root / package).resolve())
        with self._lock:
            previous = self._keys.get(real)
            self._keys[real] = credential
        opened = self.open(package)
        if not isinstance(opened, Package) or not opened.encrypted:
            with self._lock:
                if previous is None:
                    self._keys.pop(real, None)
                else:
                    self._keys[real] = previous
        return opened

    def lock(self, package: str) -> bool:
        """Forget the key of `package` and its decrypted contents. True if there was a key."""
        real = str((self.root / package).resolve())
        with self._lock:
            had = self._keys.pop(real, None) is not None
        self.forget(package)
        return had

    def open(self, package: str) -> Package | Diagnostic:
        """The package file at root-relative `package`, opened and checked by mdq, or why it cannot be opened."""
        real = (self.root / package).resolve()
        if not real.is_relative_to(self.root) or not real.is_file():
            return Diagnostic("MDQ_READER_NOT_FOUND", f"no such package: {package}", path=package)
        st = real.stat()
        if st.st_size > MAX_PACKAGE_BYTES:
            return Diagnostic("MDQ_RESOURCE_LIMIT", f"package {package}: larger than {MAX_PACKAGE_BYTES} bytes",
                              path=package)
        cred = self.credential(package)
        key = (str(real), st.st_mtime_ns, st.st_size, cred)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                return hit if hit.path == package else replace(hit, path=package)
        with open(real, "rb") as f:
            data = f.read(MAX_PACKAGE_BYTES + 1)
        opened = open_package(package, data, passphrase=cred.passphrase if cred else None,
                              identities=cred.identities if cred else ())
        if isinstance(opened, Package):
            with self._lock:
                self._cache[key] = opened
                while len(self._cache) > CACHE_SIZE:
                    self._cache.popitem(last=False)
        return opened

    def forget(self, package: str | None = None) -> None:
        """Drop opened packages from memory (all, or the ones at `package`)."""
        with self._lock:
            if package is None:
                self._cache.clear()
                return
            real = str((self.root / package).resolve())
            for key in [k for k in self._cache if k[0] == real]:
                del self._cache[key]

    def canonical(self, path: str) -> str:
        """The document `path` opens: a package's own path gives its entrypoint's (`report.mdq/document.md`), so
        relative links, snapshots and approvals use the member's path. Other paths are returned as they are."""
        where = self.locate(path)
        if where.package is None or where.member != "":
            return path
        opened = self.open(where.package)
        return opened.entry_path if isinstance(opened, Package) else path

    def is_file(self, path: str) -> bool:
        """True if root-relative `path` is a file: in the folder (under the root), a package, or a member of a
        package that opens (a locked or broken package has no members as far as links are concerned)."""
        where = self.locate(path)
        if where.package is None:
            real = (self.root / path.lstrip("/")).resolve()
            return real.is_relative_to(self.root) and real.is_file()
        if where.member == "":
            return True
        opened = self.open(where.package)
        return isinstance(opened, Package) and opened.read(where.member) is not None

    def member_bytes(self, path: str) -> bytes | None:
        """The bytes of the package member at root-relative `path`; None if `path` is not inside a package, or the
        package does not open, or it has no such member."""
        where = self.locate(path)
        if where.package is None or where.member == "":
            return None
        opened = self.open(where.package)
        return opened.read(where.member) if isinstance(opened, Package) else None

    def resolve(self, path: str) -> tuple[Package | None, Diagnostic | None]:
        """For a root-relative document path: the opened package it is in (None for a folder document), or the
        diagnostic saying why that package cannot be opened."""
        where = self.locate(path)
        if where.package is None:
            return None, None
        opened = self.open(where.package)
        if isinstance(opened, Diagnostic):
            return None, opened
        return opened, None


def compile_document(store: PackageStore, path: str, **options: object) -> tuple[str, Outcome]:
    """Compile root-relative `path`, in the folder or in a package, with compile_file's `options`. Returns the
    document's path (a package's own path becomes its entrypoint's, `report.mdq/document.md`, so relative links
    resolve inside the package) and the outcome. A package that cannot be opened is the outcome's one diagnostic."""
    package, problem = store.resolve(path)
    if problem is not None:
        return path, Outcome(None, (problem,))
    if package is not None and package.member(path) == "":
        path = package.entry_path
    return path, compile_file(store.root, path, package=package, **options)  # type: ignore[arg-type]


def compile_version(store: PackageStore, path: str, data: bytes, **options: object) -> tuple[str, Outcome]:
    """R12.3: compile root-relative `path` as it was in an older version. `data` is that version's bytes of the file
    that is versioned: the document itself, or the whole package it is in (R12.1). The rest of the project is read
    as it is now. An encrypted package's old version needs the key the user gave (kept in memory, R6.4)."""
    where = store.locate(path)
    if where.package is None:
        return path, compile_file(store.root, path, replaced={path: data}, **options)  # type: ignore[arg-type]
    cred = store.credential(where.package)
    opened = open_package(where.package, data, passphrase=cred.passphrase if cred else None,
                          identities=cred.identities if cred else ())
    if isinstance(opened, Diagnostic):
        return path, Outcome(None, (opened,))
    if opened.member(path) == "":
        path = opened.entry_path
    member = opened.member(path)
    if member and opened.read(member) is None:
        now = store.open(where.package)
        if isinstance(now, Package) and now.entry_path == path:
            # The package's own entry document: in the older version, its entrypoint then.
            path, member = opened.entry_path, opened.entrypoint
    if not member or opened.read(member) is None:
        return path, Outcome(None, (Diagnostic("MDQ_READER_NOT_FOUND",
                                               f"{path} is not in this version of the package", path=path),))
    return path, compile_file(store.root, path, package=opened, **options)  # type: ignore[arg-type]


# --- the manifest view (R6.3) -------------------------------------------------------------------------------------

_DOCUMENT_MEMBERS = (".md", ".mdq")
_IMAGE_MEMBERS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg")
_TEXT_MEMBERS = (".yaml", ".yml", ".json", ".bib", ".csv", ".tsv", ".txt", ".toml")


@dataclass(frozen=True)
class MemberInfo:
    name: str  # as stored in the archive
    kind: str  # document | image | text | other: what the page can do with it (open, show, show as text, nothing)
    size: int  # bytes, uncompressed


@dataclass(frozen=True)
class PackageView:
    """What the page's Package section shows for a document in a package."""

    path: str  # the package file, root-relative
    member: str  # the member shown ("" if the package could not be opened)
    state: str  # open | locked (encrypted, no accepted key yet) | broken (mdq refused it)
    encrypted: bool
    manifest: dict[str, object] | None = None  # format, version, entrypoint, features
    files: tuple[MemberInfo, ...] = ()
    requests: dict[str, object] | None = None  # requirements and security, as requests
    problem: str | None = None  # why it is locked or broken (mdq's message)
    key: str | None = None  # R6.4: "passphrase" or "identity" if the user gave a key this session (never the key)


def _kind(name: str) -> str:
    lower = name.lower()
    if lower.endswith(_DOCUMENT_MEMBERS):
        return "document"
    if lower.endswith(_IMAGE_MEMBERS):
        return "image"
    return "text" if lower.endswith(_TEXT_MEMBERS) else "other"


def package_view(store: PackageStore, path: str) -> PackageView | None:
    """The Package section for root-relative document `path`, or None if it is not in a package."""
    where = store.locate(path)
    if where.package is None:
        return None
    opened = store.open(where.package)
    cred = store.credential(where.package)
    if isinstance(opened, Diagnostic):
        locked = opened.hint in (ENCRYPTED_HINT, KEY_REJECTED_HINT)
        return PackageView(where.package, "", "locked" if locked else "broken",
                           locked or where.package.lower().endswith(".mdq.age"), problem=opened.message,
                           key=cred.kind if cred else None)
    # R14: the reader's own data (the package's history) is not one of the package's files
    files = tuple(MemberInfo(n, _kind(n), len(opened.read(n) or b"")) for n in opened.files
                  if not n.startswith(READER_DIR))
    return PackageView(opened.path, where.member or opened.entrypoint, "open", opened.encrypted, dict(opened.manifest),
                       files, dict(opened.requests), key=cred.kind if cred and opened.encrypted else None)
