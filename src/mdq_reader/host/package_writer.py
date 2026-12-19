"""Write one member of a `.mdq` package (R13.7): the package with that member's bytes replaced, everything else kept.

mdq reads packages but has no writer yet, so the reader rewrites the ZIP archive with Python's `zipfile`
(DECISIONS.md R13.7). It never decides on its own what a valid package is: the caller opens the new bytes with mdq
(`open_package`) and saves them only if mdq accepts them and the member reads back as written.

- Only a plain (ZIP) package is written. An encrypted package (`.mdq.age`, or an age header) is refused: writing
  it would need age encryption, which the reader does not do.
- Every other member keeps its name, order, compression method, date and attributes, and the archive its
  comment; their contents are copied as they are (decompressed and compressed again: the bytes inside are the same).
- Only an existing member is replaced: a save never adds or renames a member, except the reader's own data under
  `.mdq-reader/` (R14: the package's history), which it adds, replaces and removes.
- R6.10 (Victor, 2026-12-18): `package_from_page` makes the smallest package around a plain `.mdq` page: the
  manifest and the page as its entrypoint (spec/package.md: a root `manifest.yaml` and a Markdown entrypoint).
- R6.8 (Victor, 2026-12-17): `add_member` adds ONE new member the user named ("New file in package"). It never
  replaces one, and refuses names mdq or `zipfile` could read differently (see `member_name`).
- The archive was already checked by mdq when the user opened it; this module still bounds what it expands
  (MAX_EXPANDED_BYTES) and refuses names that `zipfile` would treat differently from mdq (duplicates).
"""
from __future__ import annotations

import io
import zipfile
import zlib
from collections.abc import Mapping

__all__ = ["ENTRYPOINT", "MAX_EXPANDED_BYTES", "READER_DIR", "PackageWriteError", "add_member", "is_encrypted",
           "member_name", "package_from_page", "replace_member", "rewrite", "strip_reader_data"]

MAX_EXPANDED_BYTES = 512 * 1024 * 1024  # all members together, decompressed
READER_DIR = ".mdq-reader/"  # R14: the reader's own data inside a package (its history)
READER_RATIO = 50  # a new member that would compress more than this is stored uncompressed (mdq's limit is 100)
_DATE = (2026, 1, 1, 0, 0, 0)  # added members get a fixed date: the archive says nothing about when it was saved
_AGE_MAGIC = (b"age-encryption.org/", b"-----BEGIN AGE ENCRYPTED FILE-----")


def is_encrypted(data: bytes) -> bool:
    """True if `data` starts like an age file (a whole-package encrypted `.mdq.age`)."""
    return data.startswith(_AGE_MAGIC)


class PackageWriteError(Exception):
    """A package the reader will not write."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def replace_member(data: bytes, member: str, content: bytes) -> bytes:
    """The package `data` with member `member` holding `content` instead."""
    return rewrite(data, {member: content})


MAX_MEMBER_NAME = 255  # bytes of UTF-8, like a file name on disk
_BAD_CHARS = set('\\:*?"<>|') | {chr(c) for c in range(32)} | {chr(127)}


def member_name(name: str) -> str:
    """R6.9: `name` (typed by the user) as a new member name, or PackageWriteError. `/` makes folders
    (`notes/day1.md`). Refused: an absolute path, `.` or `..` or empty parts, a backslash, a colon (mdq reads it as
    a scheme or drive), control characters, characters some systems cannot store, parts that start or end with a
    space or end with a dot, the package's manifest and the reader's own folder."""
    name = name.strip()
    parts = name.split("/")
    if (not name or len(name.encode()) > MAX_MEMBER_NAME or name.startswith("/")
            or any(p in ("", ".", "..") or p != p.strip() or p.endswith(".") for p in parts)
            or any(c in _BAD_CHARS for c in name)):
        raise PackageWriteError("MDQ_READER_BAD_NAME", f"not a file name a package can hold: {name!r}")
    if name.lower() == "manifest.yaml" or (name + "/").lower().startswith(READER_DIR):
        raise PackageWriteError("MDQ_READER_BAD_NAME", f"{name} is kept for the package itself")
    return name


ENTRYPOINT = "document.md"  # R6.10: the page's name inside the package it becomes (as in spec/package.md's example)
# The manifest of a page made a package: the fields spec/package.md requires, as in the samples (`core, package`)
PAGE_MANIFEST = f"format: mdq\nversion: '0.1'\nentrypoint: {ENTRYPOINT}\nfeatures: [core, package]\n".encode()


def package_from_page(page: bytes) -> bytes:
    """R6.10: a package holding only `manifest.yaml` and the page `page` (bytes kept as they are) as `document.md`.
    The caller has mdq open it and compile the page before writing anything."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for name, body in (("manifest.yaml", PAGE_MANIFEST), (ENTRYPOINT, page)):
            info = zipfile.ZipInfo(name, date_time=_DATE)
            info.compress_type = _compress_type(body)
            info.external_attr = 0o644 << 16
            target.writestr(info, body)
    return out.getvalue()


def add_member(data: bytes, name: str, content: bytes) -> bytes:
    """R6.9: the package `data` with a NEW member `name` holding `content`, at the end; 409-like error if a member
    (or a folder of members) already has that name, whatever the letter case."""
    name = member_name(name)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as source:
            names = [i.filename for i in source.infolist()]
    except zipfile.BadZipFile as e:
        raise PackageWriteError("MDQ_READER_BAD_PACKAGE", f"not a ZIP archive: {e}") from None
    lower = name.lower()
    for n in names:
        n = n.lower()
        if n == lower or n.startswith(lower + "/") or lower.startswith(n.rstrip("/") + "/"):
            raise PackageWriteError("MDQ_READER_NAME_TAKEN", f"the package already has {name} (or a file in its way)")
    return rewrite(data, {name: content}, added=True)


def _compress_type(body: bytes) -> int:
    """How to store a new member: deflated, unless it would compress more than READER_RATIO times (mdq refuses a
    member whose ratio passes its limit, 100, as a zip bomb), then stored as it is."""
    if len(body) < 1024:
        return zipfile.ZIP_DEFLATED
    packed = zlib.compressobj(6, zlib.DEFLATED, -15)
    size = len(packed.compress(body)) + len(packed.flush())
    return zipfile.ZIP_STORED if size * READER_RATIO < len(body) else zipfile.ZIP_DEFLATED


def rewrite(data: bytes, changes: Mapping[str, bytes | None], *, added: bool = False) -> bytes:
    """The package `data` with `changes` made: a name with bytes replaces that member (or, under `.mdq-reader/`
    only, adds it at the end); a name with None removes that member (only under `.mdq-reader/`). R14: the history
    a package keeps inside it lives there, and is the only thing the reader adds or removes. `added` (R6.9, only
    from `add_member`, which checked the name): new members outside `.mdq-reader/` may be added too."""
    if data.startswith(_AGE_MAGIC):
        raise PackageWriteError("MDQ_READER_NOT_SAVED",
                                "an encrypted package is rewritten only once decrypted (R14.4)")
    try:
        source = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise PackageWriteError("MDQ_READER_BAD_PACKAGE", f"not a ZIP archive: {e}") from None
    with source:
        infos = source.infolist()
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            raise PackageWriteError("MDQ_READER_BAD_PACKAGE", "the package has two members with the same name")
        for name, body in changes.items():
            ours = name.startswith(READER_DIR)
            if name not in names and not ((ours or added) and body is not None):
                raise PackageWriteError("MDQ_READER_NOT_FOUND", f"no member {name} in the package")
            if body is None and not ours:
                raise PackageWriteError("MDQ_READER_NOT_SAVED", f"only the reader's own data is removed: {name}")
        sizes = {i.filename: i.file_size for i in infos}
        for name, body in changes.items():
            if body is None:
                sizes.pop(name, None)
            else:
                sizes[name] = len(body)
        if sum(sizes.values()) > MAX_EXPANDED_BYTES:
            raise PackageWriteError("MDQ_READER_TOO_BIG", "the package would be too big")
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as target:
            target.comment = source.comment
            for info in infos:
                if info.filename in changes and changes[info.filename] is None:
                    continue
                copy = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                copy.compress_type = info.compress_type
                copy.external_attr = info.external_attr
                copy.create_system = info.create_system
                copy.comment = info.comment
                body = changes.get(info.filename)
                if body is None:
                    body = source.read(info)  # read() checks each CRC
                elif info.filename.startswith(READER_DIR):
                    copy.compress_type = _compress_type(body)
                target.writestr(copy, body)
            for name, body in changes.items():
                if name not in sizes or name in names or body is None:
                    continue
                info = zipfile.ZipInfo(name, date_time=_DATE)
                info.compress_type = _compress_type(body)
                info.external_attr = 0o644 << 16
                target.writestr(info, body)
    return out.getvalue()


def strip_reader_data(data: bytes) -> bytes:
    """R14.3: the package `data` without the reader's own members (`.mdq-reader/...`: its history)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as source:
            ours = [i.filename for i in source.infolist() if i.filename.startswith(READER_DIR)]
    except zipfile.BadZipFile as e:
        raise PackageWriteError("MDQ_READER_BAD_PACKAGE", f"not a ZIP archive: {e}") from None
    return rewrite(data, dict.fromkeys(ours))
