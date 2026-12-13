"""The audit log (R5.5): every change to the user's network policy and every use of the network, in the user's folder
(`audit.jsonl` in the folder of host/userdir.py, one JSON object per line, newest last). Never in a project.

What is written: the time, the event, the document (its real path), hosts, mdq's codes, the policy mdq applied, and
each fetched value's source identity (origin and mdq's declaration key) with its retrieval time. What is never
written: values, full URLs (their path or query could identify a person or an account), headers or response text.

Events: `settings` (the new settings), `approve` / `withdraw` (a document and its hosts), `refresh` (one per Refresh:
the effective policy and each value's outcome), `refused` (a Refresh asked for a document that is not approved).

The log is append-only for the reader. Past 5 MiB it is renamed to `audit.1.jsonl` (replacing an older one) and a new
one is started. Reading tolerates a damaged line (it is skipped, not fatal).
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

__all__ = ["AUDIT_FILE", "AuditLog"]

AUDIT_FILE = "audit.jsonl"
MAX_BYTES = 5 * 1024 * 1024
MAX_READ = 2000


@dataclass
class AuditLog:
    folder: Path | None  # None: kept in memory (tests, no settings folder)
    _memory: list[dict[str, object]] = field(default_factory=list)

    def append(self, at: str, event: str, **details: object) -> dict[str, object]:
        record: dict[str, object] = {"at": at, "event": event, **details}
        if self.folder is None:
            self._memory.append(record)
            return record
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.folder / AUDIT_FILE
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            os.replace(path, self.folder / "audit.1.jsonl")
        line = json.dumps(record, ensure_ascii=False, sort_keys=True, default=str) + "\n"
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line)
        return record

    def records(self, limit: int = MAX_READ) -> list[dict[str, object]]:
        """The newest `limit` records, newest first."""
        if self.folder is None:
            return list(reversed(self._memory))[:limit]
        path = self.folder / AUDIT_FILE
        if not path.is_file():
            return []
        out = []
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line, parse_float=Decimal)
                except ValueError:
                    continue  # a damaged line is skipped
                if isinstance(r, dict):
                    out.append(r)
        return list(reversed(out))[:limit]

    def fetched(self, document: str) -> set[tuple[str, str]]:
        """(source key, retrieved_at) of every value a Refresh on this computer fetched and recorded for `document`."""
        seen: set[tuple[str, str]] = set()
        for r in self.records():
            if r.get("event") == "refresh" and r.get("document") == document and r.get("recorded"):
                for v in r.get("values", []):  # type: ignore[union-attr]
                    if isinstance(v, Mapping) and v.get("ok"):
                        seen.add((str(v.get("key")), str(v.get("retrieved_at"))))
        return seen
