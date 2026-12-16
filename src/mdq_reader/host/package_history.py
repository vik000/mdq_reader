"""The version history a `.mdq` package keeps inside itself (R14), as reader data, so it travels with the file.

Plain files keep their history in the project's `.mdq-reader/versions/` (R12). A package instead holds it in its
own ZIP, one JSON member per edited member (DECISIONS.md R14 plan):

    .mdq-reader/history/<member>.json
    {"version": 1, "member": "document.md",
     "entries": [{"id": "original", "at": "...", "size": 120, "sha256": "...", "note": "before the first change",
                  "stored": "full", "text": "# Hello\\n"},
                 {"id": "v0001", ..., "stored": "diff", "diff": {"version": 1, "base": "...", "ops": [...]}},
                 {"id": "v0002", ..., "stored": "full", "text": "..."}]}

The same rules as R12.8: the original, the latest and every CHECKPOINT-th version are whole (`text`); every other
version is a diff (`diff`) that turns the NEXT version back into it. Every rebuilt version is checked against its
SHA-256, so a damaged history is reported and never shown. One member per edited member, not one per version: mdq
refuses a package with more than 1,000 members.

R14.5: the history of a plain package can be sealed: every history member is moved into ONE encrypted member,
`.mdq-reader/history.age`, an age file (passphrase) holding `{"version": 1, "histories": {member: <the member's
history JSON as text>}}`. The document stays readable by anyone; the history needs its passphrase.

This module works on bytes in memory and never writes a file: the caller puts the members it returns into the
package (host/package_writer.py), has mdq check the result and saves it (api/app.py).

A package is untrusted: a history member is size-limited and shape-checked before anything is read from it.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal

from mdq_reader.host.mdq_adapter import age_decrypt, age_encrypt  # mdq's own age code, through the adapter
from mdq_reader.host.versions import (
    CHECKPOINT,
    ORIGINAL,
    Version,
    VersionError,
    apply_patch,
    check_entries,
    make_patch,
    next_id,
    sha256,
)

__all__ = ["HISTORY_DIR", "MAX_HISTORY_BYTES", "SEALED", "Entry", "history_member", "load", "open_sealed", "read",
           "record", "seal", "versions"]

HISTORY_DIR = ".mdq-reader/history/"
SEALED = ".mdq-reader/history.age"  # R14.5: the whole history, encrypted with its own passphrase
MAX_HISTORY_BYTES = 16 * 1024 * 1024  # mdq's own limit for one member
_EXTRA = frozenset({"text", "diff"})


@dataclass(frozen=True)
class Entry:
    """One version in a package's history: the Version (id, time, size, hash, note, how stored) and its content,
    either the whole text (`stored == "full"`) or the diff from the next version (`stored == "diff"`)."""

    version: Version
    text: str | None = None
    diff: dict | None = None


def history_member(member: str) -> str:
    """The name of the history member for package member `member`."""
    return f"{HISTORY_DIR}{member}.json"


def _damaged(member: str, why: object) -> VersionError:
    return VersionError("MDQ_READER_BAD_VERSIONS",
                        f"the history of {member} inside the package is damaged: {why}. The document itself is not "
                        f"affected; Share without history makes a copy without it", status=409)


def parse(raw: bytes, member: str) -> list[Entry]:
    """The entries of a history member's bytes, oldest first. VersionError if it is damaged."""
    try:
        if len(raw) > MAX_HISTORY_BYTES:
            raise ValueError("too big")
        data = json.loads(raw.decode("utf-8"), parse_float=Decimal)  # no float, ever (R4.6)
        if not isinstance(data, dict) or set(data) != {"version", "member", "entries"}:
            raise ValueError("wrong keys")
        if data["version"] != 1 or data["member"] != member:
            raise ValueError("wrong version or member")
        found = check_entries(data["entries"], _EXTRA)
        out = []
        for version, e in zip(found, data["entries"], strict=True):
            if version.stored == "full":
                if set(e) & _EXTRA != {"text"} or not isinstance(e["text"], str):
                    raise ValueError(f"{version.label} has no text")
                out.append(Entry(version, text=e["text"]))
            else:
                if set(e) & _EXTRA != {"diff"} or not isinstance(e["diff"], dict):
                    raise ValueError(f"{version.label} has no diff")
                out.append(Entry(version, diff=e["diff"]))
    except (UnicodeDecodeError, ValueError, KeyError) as e:
        raise _damaged(member, e) from None
    return out


def dump(member: str, entries: list[Entry]) -> bytes:
    """The bytes of the history member holding `entries`."""
    out = []
    for e in entries:
        v = e.version
        item: dict[str, object] = {"id": v.id, "at": v.at, "size": v.size, "sha256": v.sha256, "note": v.note,
                                   "stored": v.stored}
        if v.stored == "full":
            item["text"] = e.text
        else:
            item["diff"] = e.diff
        out.append(item)
    text = json.dumps({"version": 1, "member": member, "entries": out}, indent=1, ensure_ascii=False)
    return (text + "\n").encode("utf-8")


def load(files: Mapping[str, bytes] | Callable[[str], bytes | None], member: str) -> list[Entry]:
    """The history of `member`, from a package's members (a mapping or a `read(name)` function). [] if it has none."""
    raw = files.get(history_member(member)) if isinstance(files, Mapping) else files(history_member(member))
    return [] if raw is None else parse(raw, member)


def versions(entries: list[Entry]) -> tuple[Version, ...]:
    return tuple(e.version for e in entries)


def _text(data: bytes, member: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise VersionError("MDQ_READER_NOT_SAVED", f"{member} is not UTF-8 text: only text keeps a history",
                           status=400) from None


def read(entries: list[Entry], vid: str, member: str) -> bytes:
    """The bytes of version `vid`, rebuilt from the nearest whole copy after it, every step checked."""
    at = next((i for i, e in enumerate(entries) if e.version.id == vid), None)
    if at is None:
        raise VersionError("MDQ_READER_NO_VERSION", f"{member} has no version {vid!r}", status=404)
    end = at
    while entries[end].version.stored == "diff":
        end += 1  # the last entry is always whole (check_entries)
    data = (entries[end].text or "").encode("utf-8")
    if sha256(data) != entries[end].version.sha256:
        raise _damaged(member, f"{entries[end].version.label} does not match its hash")
    for i in range(end - 1, at - 1, -1):
        e = entries[i]
        try:
            data = apply_patch(data, json.dumps(e.diff, ensure_ascii=False).encode("utf-8"))
        except (ValueError, TypeError, UnicodeDecodeError) as why:
            raise _damaged(member, f"{e.version.label} cannot be rebuilt: {why}") from None
        if sha256(data) != e.version.sha256:
            raise _damaged(member, f"{e.version.label} does not match its hash")
    return data


def record(entries: list[Entry], member: str, current: bytes, new: bytes, note: str,
           clock: Callable[[], str]) -> tuple[list[Entry], Version]:
    """The history after saving `new` over `current` (the member's bytes now): the original kept the first time,
    "changed outside the reader" if the member differs from the last version, then the new version. The version that
    was the latest becomes a diff from the new one unless it must stay whole (R12.8 rules)."""
    out = list(entries)

    def add(data: bytes, text_note: str) -> Version:
        vid = ORIGINAL if not out else next_id(list(versions(out)))
        version = Version(vid, clock(), len(data), sha256(data), text_note[:500])
        previous = out[-1] if out else None
        out.append(Entry(version, text=_text(data, member)))
        if previous is not None and previous.version.id != ORIGINAL and previous.version.stored == "full" \
                and previous.version.number % CHECKPOINT != 0:
            patch = make_patch(data, (previous.text or "").encode("utf-8"))
            if patch is not None:
                out[-2] = Entry(replace(previous.version, stored="diff"), diff=json.loads(patch, parse_float=Decimal))
        return version

    if not out:
        add(current, "before the first change")
    elif out[-1].version.sha256 != sha256(current):
        add(current, "changed outside the reader")
    return out, add(new, note)


# --- R14.5 a sealed (encrypted) history ---------------------------------------------------------------------------

def seal(histories: Mapping[str, bytes], passphrase: str) -> bytes:
    """The `.mdq-reader/history.age` member holding `histories` ({member: history member bytes})."""
    body = {"version": 1, "histories": {m: raw.decode("utf-8") for m, raw in sorted(histories.items())}}
    return age_encrypt(json.dumps(body, ensure_ascii=False).encode("utf-8"), passphrase=passphrase)


def open_sealed(data: bytes, passphrase: str) -> dict[str, bytes]:
    """The histories in a sealed history member. KeyRejected if the passphrase does not open it; VersionError if it
    opens but is damaged."""
    plain = age_decrypt(data, passphrase=passphrase)
    try:
        if len(plain) > MAX_HISTORY_BYTES * 4:
            raise ValueError("too big")
        body = json.loads(plain.decode("utf-8"), parse_float=Decimal)
        if not isinstance(body, dict) or set(body) != {"version", "histories"} or body["version"] != 1 \
                or not isinstance(body["histories"], dict) \
                or not all(isinstance(k, str) and isinstance(v, str) for k, v in body["histories"].items()):
            raise ValueError("not a sealed history")
    except (UnicodeDecodeError, ValueError) as e:
        raise _damaged("this package", e) from None
    return {m: v.encode("utf-8") for m, v in body["histories"].items()}
