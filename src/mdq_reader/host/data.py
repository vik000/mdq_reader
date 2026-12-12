"""A document's data as the reader shows it (R4): variables, declared values, host inputs, calc results.

Everything here is JSON-ready and every number is TEXT. mdq computes with exact decimals and hands them over as
`decimal.Decimal`; the reader turns them into their canonical decimal string at this boundary and never into a
Python `float` or a JSON number, so no value ever passes through binary floating point (the R4 gate). The page
shows the text as it is and does no arithmetic.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

__all__ = ["CalcBlockData", "CalcResult", "Declared", "DocumentData", "InputSpec", "ObservationData", "Row",
           "SourceSpec", "decimal_text", "rows"]

# Limits for the variables panel: a variable file can be large, the panel is for reading, not for dumping data.
MAX_ROWS = 2000
MAX_DEPTH = 8
MAX_TEXT = 2000


def decimal_text(d: Decimal) -> str:
    """Canonical decimal text, never exponent notation (mdq already normalises; this is a guard)."""
    if not d.is_finite():  # mdq never produces these; refuse rather than show "NaN"
        raise ValueError(f"not a finite decimal: {d}")
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


@dataclass(frozen=True)
class Row:
    """One variable in the panel. `name` is the path used in the document (`rooms[0].floor`); `kind` is
    number | string | boolean | null | list | map; `text` is how mdq would interpolate it (lists and maps:
    a count, since they cannot be interpolated)."""

    name: str
    kind: str
    text: str


def _scalar(value: object) -> tuple[str, str] | None:
    if value is None:
        return "null", ""
    if isinstance(value, bool):
        return "boolean", "true" if value else "false"
    if isinstance(value, Decimal):
        return "number", decimal_text(value)
    if isinstance(value, int):  # mdq gives Decimal; accept int defensively, never float
        return "number", str(value)
    if isinstance(value, str):
        return "string", value[:MAX_TEXT]
    return None


def rows(value: object, prefix: str = "") -> tuple[tuple[Row, ...], bool]:
    """Flatten a metadata value into rows, depth-first in document order. Returns (rows, truncated)."""
    out: list[Row] = []
    truncated = False

    def walk(v: object, name: str, depth: int) -> None:
        nonlocal truncated
        if len(out) >= MAX_ROWS:
            truncated = True
            return
        s = _scalar(v)
        if s is not None:
            out.append(Row(name, *s))
            return
        if isinstance(v, float):
            raise TypeError("a float reached the reader's data layer")  # never: mdq refuses floats
        if isinstance(v, dict):
            if name:
                out.append(Row(name, "map", f"{len(v)} {'entry' if len(v) == 1 else 'entries'}"))
            if depth >= MAX_DEPTH:
                truncated = truncated or bool(v)
                return
            for k, child in v.items():
                walk(child, f"{name}.{k}" if name else str(k), depth + 1)
            return
        if isinstance(v, (list, tuple)):
            out.append(Row(name, "list", f"{len(v)} {'item' if len(v) == 1 else 'items'}"))
            if depth >= MAX_DEPTH:
                truncated = truncated or bool(v)
                return
            for i, child in enumerate(v):
                walk(child, f"{name}[{i}]", depth + 1)
            return
        raise TypeError(f"unexpected metadata value {type(v).__name__}")

    walk(value, prefix, 0)
    return tuple(out), truncated


@dataclass(frozen=True)
class Declared:
    """A declared variable with its value (from a snapshot or a host input)."""

    name: str
    type: str  # number | string | boolean | date
    text: str
    unit: str | None
    retrieved_at: str | None  # set for snapshot values
    source: str | None  # "http quotes (https://host:443)" for source variables, None for host inputs


@dataclass(frozen=True)
class InputSpec:
    """A host-supplied variable (declared with a type and no source): the reader asks the user for it."""

    name: str
    type: str  # number | string | boolean | date
    unit: str | None
    value: str | None  # what the user supplied, as text; None = not supplied


@dataclass(frozen=True)
class SourceSpec:
    """A variable the document declares with a network source (F16, R5): where it would come from, and what the
    project's snapshot holds for it. Nothing here was fetched by opening the document."""

    name: str
    type: str  # number | string | boolean | date
    unit: str | None
    url: str | None  # the URL with its arguments filled in (http sources); None for other kinds
    host: str | None  # the URL's host name, what the user approves
    kind: str  # "http", or a `reader:` kind the reader does not support
    named: str | None  # the named source under `sources:`, if any
    status: str  # "recorded": the snapshot has a value; "missing": none yet; "changed": the declaration changed
    value: str | None  # the recorded value as text (numbers exact), None if none
    retrieved_at: str | None  # when it was retrieved


@dataclass(frozen=True)
class ObservationData:
    """An exchange-rate observation that a `to <currency>` conversion applied (mdq's provenance)."""

    id: str | None
    from_currency: str
    to_currency: str
    rate: str
    observed_at: str
    provider: str
    market: str | None


@dataclass(frozen=True)
class CalcResult:
    name: str
    line: int
    column: int
    type: str  # decimal | quantity | money
    value: str  # the exact decimal as text
    unit: str | None  # catalogue symbol (quantity)
    unit_name: str | None  # from the unit catalogue, e.g. "kilometre"; None if not listed there
    currency: str | None  # ISO 4217 code (money)
    display: str  # mdq's own rendering, as interpolated in the document
    observations: tuple[ObservationData, ...] = ()


@dataclass(frozen=True)
class CalcBlockData:
    path: str
    line: int  # the opening fence
    source: str
    results: tuple[CalcResult, ...]


@dataclass(frozen=True)
class DocumentData:
    """Everything the R4 panels show for one compiled document."""

    document: tuple[Row, ...]  # top-level metadata other than `variables` (`{{document.title}}`)
    variables: tuple[Row, ...]  # `variables:` after files are loaded and declarations replaced by values
    truncated: bool
    declared: tuple[Declared, ...]
    calc: tuple[CalcBlockData, ...]
    unit_catalogue: str  # the catalogue version mdq evaluated with
