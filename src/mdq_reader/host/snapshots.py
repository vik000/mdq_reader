"""Recorded source values (R5.2): what Refresh fetched, replayed offline every time the document is opened.

One file per document, in the project: `.mdq-reader/snapshots/<document path>.json` under the root (DECISIONS.md,
R5 plan: committed with the project, it reproduces the same view on any machine, without network):

    {"version": 1, "document": "portfolio.mdq", "refreshed_at": "2026-12-12T10:00:00Z",
     "entries": [{"name": "price", "type": "number", "value": "187.25", "unit": "USD",
                  "retrieved_at": "2026-12-12T10:00:00Z",
                  "source": {"kind": "http", "named": "quotes", "origin": "https://quotes.example:443",
                             "key": "<64 hex digits>"}}]}

Entries are mdq snapshot entries (`mdq.test_source` results). A number's value is written as decimal text and read
back as an exact Decimal, never a float. A snapshot is data, not permission: it never causes a fetch, and mdq
refuses an entry whose declaration has changed since it was recorded.

The project is untrusted: the file is size-limited and shape-checked (a broken one is one warning and the document
opens as if it had none), and the reader never follows a symbolic link inside `.mdq-reader/` when reading or
writing, so a project cannot make Refresh write anywhere else.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path, PurePosixPath

from mdq_reader.host.data import decimal_text
from mdq_reader.host.diagnostics import Diagnostic

__all__ = ["SNAPSHOT_DIR", "Snapshot", "SnapshotError", "load_snapshot", "recorded", "save_snapshot", "snapshot_path"]

SNAPSHOT_DIR = ".mdq-reader/snapshots"
MAX_BYTES = 4 * 1024 * 1024
MAX_ENTRIES = 1000
_ENTRY_KEYS = {"name", "type", "value", "unit", "retrieved_at", "source"}
_SOURCE_KEYS = {"kind", "named", "origin", "key"}
_NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", re.ASCII)


class SnapshotError(Exception):
    """The snapshot cannot be written (a symbolic link in the way, a path outside the root)."""


@dataclass(frozen=True)
class Snapshot:
    """The recorded entries of one document (empty if none), when they were refreshed, and what is wrong with the
    file, if anything."""

    path: str  # root-relative path of the snapshot file
    entries: tuple[dict[str, object], ...] = ()
    refreshed_at: str | None = None
    exists: bool = False
    problem: Diagnostic | None = None


def snapshot_path(document: str) -> str:
    """The root-relative snapshot file of a root-relative document path."""
    p = PurePosixPath(document)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(f"not a root-relative document path: {document!r}")
    return f"{SNAPSHOT_DIR}/{p.as_posix()}.json"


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


def _bad(path: str, message: str) -> Diagnostic:
    return Diagnostic("MDQ_READER_BAD_SNAPSHOT", message, path=path, severity="warning",
                      hint="The document opens as if nothing were recorded; Refresh writes a new snapshot.")


def _entry(item: object) -> dict[str, object]:
    if not isinstance(item, dict) or set(item) != _ENTRY_KEYS:
        raise ValueError(f"an entry must have exactly the keys {', '.join(sorted(_ENTRY_KEYS))}")
    source = item["source"]
    if not isinstance(source, dict) or set(source) != _SOURCE_KEYS:
        raise ValueError(f"an entry's source must have exactly the keys {', '.join(sorted(_SOURCE_KEYS))}")
    if not all(isinstance(item[k], str) for k in ("name", "type", "retrieved_at")):
        raise ValueError("name, type and retrieved_at must be text")
    value = item["value"]
    if item["type"] == "number":
        if not (isinstance(value, str) and _NUMBER.fullmatch(value)):
            raise ValueError(f"the value of {item['name']!r} must be a decimal number written as text")
        value = Decimal(value)  # exact, never a float
    elif item["type"] == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"the value of {item['name']!r} must be true or false")
    elif not isinstance(value, str):
        raise ValueError(f"the value of {item['name']!r} must be text")
    return {**item, "value": value, "source": dict(source)}


def load_snapshot(root: Path, document: str) -> Snapshot:
    """The snapshot of `document` (root-relative). No file: an empty Snapshot. mdq checks the entries' values."""
    rel = snapshot_path(document)
    path = Path(root) / rel
    if not _no_links(Path(root), rel):
        return Snapshot(rel, problem=_bad(rel, "the snapshot path goes through a symbolic link"))
    if not path.is_file():
        return Snapshot(rel)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError(f"larger than {MAX_BYTES} bytes")
        data = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        if not isinstance(data, dict) or set(data) != {"version", "document", "refreshed_at", "entries"}:
            raise ValueError('expected {"version", "document", "refreshed_at", "entries"}')
        if data["version"] != 1 or data["document"] != document or not isinstance(data["refreshed_at"], str):
            raise ValueError("wrong version, document or refreshed_at")
        items = data["entries"]
        if not isinstance(items, list) or len(items) > MAX_ENTRIES:
            raise ValueError(f"entries must be a list of at most {MAX_ENTRIES}")
        entries = tuple(_entry(i) for i in items)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return Snapshot(rel, exists=True, problem=_bad(rel, f"the snapshot cannot be used: {e}"))
    return Snapshot(rel, entries, data["refreshed_at"], exists=True)


def _to_json(entry: Mapping[str, object]) -> dict[str, object]:
    value = entry["value"]
    if isinstance(value, Decimal):
        value = decimal_text(value)
    source = entry["source"]
    assert isinstance(source, Mapping)
    return {"name": entry["name"], "type": entry["type"], "value": value, "unit": entry.get("unit"),
            "retrieved_at": entry["retrieved_at"], "source": {k: source.get(k) for k in sorted(_SOURCE_KEYS)}}


def save_snapshot(root: Path, document: str, entries: Sequence[Mapping[str, object]], refreshed_at: str) -> str:
    """Write the snapshot of `document` atomically; returns its root-relative path. Refuses (SnapshotError) to go
    through a symbolic link."""
    root = Path(root)
    rel = snapshot_path(document)
    if not _no_links(root, rel):
        raise SnapshotError(f"{rel} goes through a symbolic link: not written")
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if not _no_links(root, rel):  # created by someone else in between
        raise SnapshotError(f"{rel} goes through a symbolic link: not written")
    data = {"version": 1, "document": document, "refreshed_at": refreshed_at,
            "entries": [_to_json(e) for e in entries]}
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)  # replaces a link at the target itself; never writes through one
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return rel


def recorded(root: Path, document: str) -> tuple[dict[str, object], ...]:
    """Just the usable entries of `document`'s snapshot (none if it has none or it is broken), for the dev tool's
    `render` and `check`, which replay snapshots like the page does."""
    try:
        return load_snapshot(root, document).entries
    except ValueError:
        return ()
