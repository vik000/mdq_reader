"""The only module that talks to the mdq library (public API only, never `mdq._internal`).

Everything else in the reader sees `Outcome` and `Diagnostic`, so a rename in mdq, or the M7 port to Rust,
changes this file alone.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from pathlib import Path, PurePath

import mdq

from mdq_reader.host.data import (
    CalcBlockData,
    CalcResult,
    Declared,
    DocumentData,
    InputSpec,
    ObservationData,
    decimal_text,
    rows,
)
from mdq_reader.host.diagnostics import Diagnostic

__all__ = ["PROFILE", "RICH_PROFILE", "Outcome", "check_policy_layer", "compile_file", "rich_profile_supported",
           "unit_catalogue_version"]

# GFM keeps tables, task lists and strikethrough in the exported Markdown, and leaves `$maths$` as written
# (the `commonmark` profile turns maths into code spans). mdq applies its plain-Markdown fallbacks: details
# become a heading, columns are linearised, callouts become a quote with a bold label, highlights lose `==`.
PROFILE = "gfm"
# `gfm` WITHOUT those fallbacks (mdq E5.5): details, columns, optional extension containers, callouts and
# highlights stay as written, for the reader's rich renderer (R3). Everything else is evaluated as for `gfm`.
RICH_PROFILE = "rich"


@cache
def rich_profile_supported() -> bool:
    """True if this mdq build has the `rich` export profile. Older builds refuse it with a ValueError; the reader
    then compiles with `gfm` and shows mdq's plain fallbacks for the constructs above."""
    try:
        mdq.compile("probe.md", mdq.MemoryFS({"probe.md": "x\n"}), profile=RICH_PROFILE)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class Outcome:
    """The result of compiling one document: Markdown to render, or None if compiling failed."""

    markdown: str | None
    diagnostics: tuple[Diagnostic, ...] = ()
    profile: str = PROFILE  # the mdq export profile used: "rich" keeps rich constructs as written
    data: DocumentData | None = None  # variables and calc results (R4); None if compiling failed
    inputs: tuple[InputSpec, ...] = ()  # host-supplied variables the user can fill in, even if compiling failed

    @property
    def ok(self) -> bool:
        return self.markdown is not None

    @property
    def needs_inputs(self) -> tuple[str, ...]:
        """The host-supplied variables still to be filled in, when that is the only reason compiling stopped
        (R4.8: the page then asks for them instead of reporting a failure). Empty otherwise."""
        if self.ok or not any(d.hint == INPUT_HINT for d in self.diagnostics):
            return ()
        return tuple(i.name for i in self.inputs if i.value is None)


def compile_file(root: str | os.PathLike[str], path: str | PurePath, *, rich: bool = True,
                 inputs: Mapping[str, str] | None = None, observations: Sequence[Mapping[str, str]] = (),
                 valuation: str | None = None, show_calc: bool = False) -> Outcome:
    """Compile the document `path` (relative to `root`, `/`-separated) offline.

    `rich`: keep MDQ's rich constructs for the rich renderer (profile `rich`, when this mdq has it); False gives
    mdq's plain-Markdown fallbacks (profile `gfm`).
    `inputs`: values the user typed for the document's host-supplied variables, as text (R4); they are typed here
    from the declarations (a number becomes an exact Decimal). Unknown names and malformed values are reported.
    `observations` and `valuation`: exchange rates for `to <currency>` conversions (host/rates.py).
    `show_calc`: keep the ```calc blocks' source in the Markdown (the calc source toggle, R4.5).

    File access is confined to `root` by mdq itself: absolute paths, `..` escapes and symlinks leading out are
    reported as MDQ_SECURITY_DENIED. Problems in the document become diagnostics; only programming errors
    (a bad `root`, a wrong argument type) raise.
    """
    root_path = Path(root)
    if not root_path.is_dir():
        raise ValueError(f"root is not a directory: {root_path}")
    if isinstance(path, PurePath):
        path = path.as_posix()
    if not isinstance(path, str):
        raise TypeError("path must be a str or a path")

    profile = RICH_PROFILE if rich and rich_profile_supported() else PROFILE
    fs = mdq.DirectoryFS(root_path)
    specs = _host_inputs(path, fs, inputs or {})
    typed, problems = _typed_inputs(specs, inputs or {})
    if problems:
        return Outcome(None, problems, profile, inputs=specs)
    try:
        result = mdq.compile(path, fs, profile=profile, inputs=typed or None,
                             calc_blocks="keep" if show_calc else "remove",
                             observations=[dict(o) for o in observations] or None, valuation=valuation)
    except mdq.MdqError as e:
        # Only document problems are caught: any other exception is a bug and should surface as a traceback.
        return Outcome(None, (_diagnostic(e, bool(observations)),), profile, inputs=specs)
    return Outcome(result.markdown, (), profile, _data(result), specs)


@cache
def _catalogue() -> mdq.UnitCatalogue:
    return mdq.unit_catalogue()


def check_policy_layer(layer: Mapping[str, object], reader_layer: Mapping[str, object]) -> tuple[
        dict[str, object] | None, str | None]:
    """mdq's view of a trusted policy layer (R5.1): the effective policy it gives with the reader's own layer and a
    document that asks for nothing, or mdq's message if mdq refuses it (a malformed host pattern, a bad limit).
    Limits above mdq's hard caps are clamped by mdq; the effective policy shows the values really used."""
    probe = mdq.MemoryFS({"probe.md": "x\n"})
    try:
        p = mdq.source_policy("probe.md", probe, host_policy=dict(layer), library_policy=dict(reader_layer))
    except mdq.MdqError as e:
        return None, str(e)
    return dict(p.effective), None


def unit_catalogue_version() -> str:
    """The version of the unit catalogue this mdq evaluates with, e.g. "0.1.0-draft"."""
    return _catalogue().version


def _host_inputs(path: str, fs: mdq.DirectoryFS, given: Mapping[str, str]) -> tuple[InputSpec, ...]:
    """The document's host-supplied variables (declared with a type and no source). If the declarations cannot
    be read, compiling reports the same problem, so none are offered here."""
    try:
        declarations = mdq.validate_sources(path, fs)
    except mdq.MdqError:
        return ()
    return tuple(InputSpec(d.name, d.type, d.unit, given.get(d.name) or None)
                 for d in declarations if d.source is None)


# A plain decimal as typed by a person: no exponent, no thousands separators, no "NaN"/"inf".
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", re.ASCII)
MAX_INPUT = 1000


def _typed_inputs(specs: tuple[InputSpec, ...], given: Mapping[str, str]) -> tuple[dict[str, object],
                                                                                tuple[Diagnostic, ...]]:
    known = {s.name: s for s in specs}
    typed: dict[str, object] = {}
    problems: list[Diagnostic] = []

    def bad(name: str, message: str) -> None:
        problems.append(Diagnostic("MDQ_READER_BAD_INPUT", f"input {name!r}: {message}",
                                   hint="Correct it in the Inputs panel."))

    for name, text in given.items():
        if not isinstance(name, str) or not isinstance(text, str):
            raise TypeError("inputs must map str to str")
        if text == "":
            continue  # an empty field means "not supplied"
        spec = known.get(name)
        if spec is None:
            bad(name, "the document declares no host-supplied variable with this name")
        elif len(text) > MAX_INPUT:
            bad(name, f"longer than {MAX_INPUT} characters")
        elif spec.type == "number":
            if _NUMBER.fullmatch(text.strip()):
                typed[name] = Decimal(text.strip())  # exact: never through float
            else:
                bad(name, f"{text!r} is not a decimal number (like 12 or 187.25)")
        elif spec.type == "boolean":
            if text in ("true", "false"):
                typed[name] = text == "true"
            else:
                bad(name, "must be true or false")
        else:  # string, date: mdq checks dates itself
            typed[name] = text
    return typed, tuple(problems)


def _data(result: mdq.Result) -> DocumentData:
    metadata = dict(result.metadata)
    variables = metadata.pop("variables", {})
    document, t1 = rows(metadata)
    variable_rows, t2 = rows(variables)
    cat = _catalogue()
    declared = tuple(Declared(
        v.name, v.type, _value_text(v.value), v.unit, v.retrieved_at,
        None if v.source is None else " ".join(str(x) for x in (v.source.get("kind"), v.source.get("named"),
                                                                 v.source.get("origin")) if x),
    ) for v in result.values)
    blocks = tuple(CalcBlockData(b.path, b.line, b.source, tuple(CalcResult(
        r.name, r.line, r.column, r.type, decimal_text(r.value), r.unit,
        None if r.unit is None or cat.get(r.unit) is None else cat.get(r.unit).name,  # type: ignore[union-attr]
        r.currency, r.display,
        tuple(ObservationData(o.id, o.from_currency, o.to_currency, decimal_text(o.rate), o.observed_at,
                              o.provider, o.market) for o in r.observations),
    ) for r in b.results)) for b in result.calc)
    return DocumentData(document, variable_rows, t1 or t2, declared, blocks, cat.version)


def _value_text(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return decimal_text(value)
    return str(value)


LEAVES_ROOT_HINT = (
    "The document reads a file outside the folder it was opened with. "
    "Open its project folder instead (mdq-reader: --root DIR)."
)


INPUT_HINT = "The document asks the reader for this value: fill it in under Inputs."
RATES_HINT = "Check the exchange rates in .mdq-reader/rates.json."
CONVERSION_HINT = ("Currency conversions need an exchange rate observed at or before the valuation time: "
                   "add one to .mdq-reader/rates.json or pick another valuation time.")


def _diagnostic(e: mdq.MdqError, with_rates: bool = False) -> Diagnostic:
    message = str(e)
    hint = None
    if e.code == "MDQ_SOURCE_INVALID" and e.path is None and with_rates:
        hint = RATES_HINT  # mdq checked the observations we passed and refused one
    if e.code == "MDQ_SOURCE_UNRESOLVED" and ("exchange-rate observation" in message
                                              or "valuation timestamp" in message):
        hint = CONVERSION_HINT
    if e.code == "MDQ_SOURCE_UNRESOLVED" and "host-supplied variable" in message:
        hint = INPUT_HINT
    # A `..` path that leaves the root usually means the root is too narrow, not that the document is hostile.
    if e.code == "MDQ_SECURITY_DENIED" and message.endswith("leaves the root") and e.path is not None:
        hint = LEAVES_ROOT_HINT
    return Diagnostic(code=e.code, message=message, path=e.path, line=e.line, column=e.column, hint=hint)
