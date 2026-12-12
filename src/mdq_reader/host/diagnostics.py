"""Diagnostics as the reader shows them: one shape for every problem, whatever produced it."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Diagnostic:
    """One problem in a document. `path`, `line` and `column` are None when the library gives no location
    (for example a missing entry file). `line` and `column` are 1-based."""

    code: str  # stable machine-readable code, e.g. "MDQ_UNDEFINED_VARIABLE"
    message: str
    path: str | None = None
    line: int | None = None
    column: int | None = None
    severity: str = "error"  # mdq only reports errors today (fail-fast); kept for warnings later
    hint: str | None = None  # what the reader suggests doing about it, if anything
