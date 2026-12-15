"""Write one member of a `.mdq` package (R13.7): the package with that member's bytes replaced, everything else kept.

mdq reads packages but has no writer yet, so the reader rewrites the ZIP archive with Python's `zipfile`
(DECISIONS.md R13.7). It never decides on its own what a valid package is: the caller opens the new bytes with mdq
(`open_package`) and saves them only if mdq accepts them and the member reads back as written.

- Only a plain (ZIP) package is written. An encrypted package (`.mdq.age`, or an age header) is refused: writing
  it would need age encryption, which the reader does not do.
- Every other member keeps its name, order, compression method, date and attributes, and the archive its
  comment; their contents are copied as they are (decompressed and compressed again: the bytes inside are the same).
- Only an existing member is replaced: a save never adds or renames a member.
- The archive was already checked by mdq when the user opened it; this module still bounds what it expands
  (MAX_EXPANDED_BYTES) and refuses names that `zipfile` would treat differently from mdq (duplicates).
"""
from __future__ import annotations

import io
import zipfile

__all__ = ["MAX_EXPANDED_BYTES", "PackageWriteError", "replace_member"]

MAX_EXPANDED_BYTES = 512 * 1024 * 1024  # all members together, decompressed
_AGE_MAGIC = (b"age-encryption.org/", b"-----BEGIN AGE ENCRYPTED FILE-----")


class PackageWriteError(Exception):
    """A package the reader will not write."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def replace_member(data: bytes, member: str, content: bytes) -> bytes:
    """The package `data` with member `member` holding `content` instead."""
    if data.startswith(_AGE_MAGIC):
        raise PackageWriteError("MDQ_READER_NOT_SAVED",
                                "an encrypted package cannot be saved yet (the reader cannot encrypt it again)")
    try:
        source = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise PackageWriteError("MDQ_READER_BAD_PACKAGE", f"not a ZIP archive: {e}") from None
    with source:
        infos = source.infolist()
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            raise PackageWriteError("MDQ_READER_BAD_PACKAGE", "the package has two members with the same name")
        if member not in names:
            raise PackageWriteError("MDQ_READER_NOT_FOUND", f"no member {member} in the package")
        if sum(i.file_size for i in infos) - source.getinfo(member).file_size + len(content) > MAX_EXPANDED_BYTES:
            raise PackageWriteError("MDQ_READER_TOO_BIG", "the package would be too big")
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as target:
            target.comment = source.comment
            for info in infos:
                copy = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                copy.compress_type = info.compress_type
                copy.external_attr = info.external_attr
                copy.create_system = info.create_system
                copy.comment = info.comment
                body = content if info.filename == member else source.read(info)  # read() checks each CRC
                target.writestr(copy, body)
    return out.getvalue()
