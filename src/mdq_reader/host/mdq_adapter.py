"""The only module that talks to the mdq library (public API only, never `mdq._internal`).

Everything else in the reader sees `Outcome` and `Diagnostic`, so a rename in mdq, or the M7 port to Rust,
changes this file alone.
"""
from __future__ import annotations

import copy
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cache
from pathlib import Path, PurePath
from urllib.parse import urlsplit

import mdq

from mdq_reader.host.data import (
    CalcBlockData,
    CalcResult,
    Declared,
    DocumentData,
    InputSpec,
    ObservationData,
    SourceSpec,
    decimal_text,
    rows,
)
from mdq_reader.host.diagnostics import Diagnostic

__all__ = [
    "PROFILE",
    "RICH_PROFILE",
    "KeyRejected",
    "Outcome",
    "OutlineBlock",
    "Package",
    "PolicyView",
    "RequestLayer",
    "SourceForm",
    "age_decrypt",
    "age_encrypt",
    "age_recipients",
    "check_policy_layer",
    "compile_file",
    "declared_sources",
    "document_policy",
    "edit_metadata",
    "fetch_source",
    "metadata_kind",
    "open_package",
    "outline",
    "read_metadata",
    "rich_profile_supported",
    "source_forms",
    "unit_catalogue_version",
    "value_text",
]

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
    sources: tuple[SourceSpec, ...] = ()  # variables with a network source (R5), even if compiling failed
    unused: tuple[str, ...] = ()  # snapshot entries for variables the document no longer declares (not passed)
    # R13.4: the files compiling it read or looked for (root-relative; a package's own path for a package), so the
    # page knows which files to watch for changes on disk
    files: tuple[str, ...] = ()
    # R14.9: the files compiling it really read, other than the document itself (root-relative; package members as
    # `<package>/<member>`): what it imports, embeds and reads data from, listed in the Data tab
    uses: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.markdown is not None

    @property
    def needs_refresh(self) -> tuple[str, ...]:
        """The sourced variables with no usable recorded value, when that is why compiling stopped (R5.2: the page
        then says nothing was fetched and how to refresh, instead of reporting a failure). Empty otherwise."""
        if self.ok or not any(d.hint in (SNAPSHOT_HINT, CHANGED_HINT) for d in self.diagnostics):
            return ()
        return tuple(s.name for s in self.sources if s.status != "recorded")

    @property
    def needs_inputs(self) -> tuple[str, ...]:
        """The host-supplied variables still to be filled in, when that is the only reason compiling stopped
        (R4.8: the page then asks for them instead of reporting a failure). Empty otherwise."""
        if self.ok or not any(d.hint == INPUT_HINT for d in self.diagnostics):
            return ()
        return tuple(i.name for i in self.inputs if i.value is None)


@dataclass(frozen=True, eq=False)
class Package:
    """An opened `.mdq` package (R6): its manifest and member names, checked by mdq. Read-only, in memory.

    `path` is where the package file is, root-relative (set by host/packages.py). A document inside it is addressed
    as `<path>/<member>`, e.g. `report.mdq/sections/costs.md`, so relative links between members work as in a
    folder. Every reader function below takes such a path plus the Package."""

    path: str
    manifest: dict[str, object]  # format, version, entrypoint, features (as declared)
    entrypoint: str  # the entrypoint member, as stored in the archive
    files: tuple[str, ...]  # member names (UTF-8, checked: no `..`, no absolute paths, no duplicates)
    encrypted: bool  # a whole-package `age` file (`.mdq.age`), decrypted with the user's key
    metadata: dict[str, object]  # the manifest's metadata (title, author, variables, ...)
    requests: dict[str, object]  # its network requests (`requirements`, `security`): requests, never grants
    _fs: object = field(repr=False, default=None)  # the mdq.PackageFS; used by this module only

    @property
    def entry_path(self) -> str:
        """The root-relative path of the entrypoint document."""
        return f"{self.path}/{self.entrypoint}"

    def member(self, path: str) -> str | None:
        """The member name of root-relative `path` inside this package ("" for the package itself), or None if
        `path` is not inside it."""
        if path == self.path:
            return ""
        prefix = self.path + "/"
        return path[len(prefix):] if path.startswith(prefix) else None

    def read(self, member: str) -> bytes | None:
        """The bytes of a member (None if there is no such member)."""
        return self._fs.read(member)  # type: ignore[attr-defined]


ENCRYPTED_HINT = "Unlock the package with its passphrase or age identity under Package, on the right."
KEY_REJECTED_HINT = "The key was not accepted: try again with another passphrase or identity."


def open_package(path: str, data: bytes, *, passphrase: str | None = None,
                 identities: Sequence[str] = ()) -> Package | Diagnostic:
    """Open the package bytes `data` (from root-relative `path`) with mdq, offline. mdq checks everything first:
    a hostile archive (`..` or absolute names, duplicates, symbolic links, zip bombs, oversized members), the
    manifest and the entrypoint. A whole-package encrypted file (`.mdq.age`) is decrypted with `passphrase` or
    `identities` (`AGE-SECRET-KEY-1...`; the caller checks their form). Problems become one diagnostic."""
    try:
        fs = mdq.PackageFS(data, passphrase=passphrase, identities=list(identities) or None)
    except ValueError as e:
        if not identities:
            raise
        # mdq refuses a malformed identity as a programming error; here it is what the user typed.
        return Diagnostic("MDQ_READER_BAD_KEY", f"package {path}: {e}", path=path, hint=KEY_REJECTED_HINT)
    except mdq.MdqError as e:
        d = _diagnostic(e)
        # Missing key ("...is encrypted and no identity or passphrase was given", "...encrypted with a passphrase and
        # none was given"), as opposed to a damaged file ("the encrypted data was modified or truncated").
        missing = e.code == "MDQ_SECURITY_DENIED" and "encrypted" in str(e) and str(e).endswith("was given")
        hint = ENCRYPTED_HINT if missing else None
        if "passphrase does not match" in str(e) or "no identity matches" in str(e):
            hint = KEY_REJECTED_HINT
        return Diagnostic(d.code, f"package {path}: {d.message}", path=path, hint=hint or d.hint)
    return Package(path, dict(fs.manifest), fs.entrypoint, tuple(fs.files), fs.encrypted, dict(fs.metadata),
                   dict(fs.requests), fs)



# --- R14: age encryption, through mdq's own age code (public since mdq E8.1g) ----------------------------------

class KeyRejected(Exception):
    """The key does not open the data (or the data is damaged). The message is mdq's."""


REENCRYPT_WORK_FACTOR = 18  # scrypt cost for a passphrase (age's own default; mdq opens up to 20)


def age_decrypt(data: bytes, *, passphrase: str | None = None, identities: Sequence[str] = ()) -> bytes:
    """The plaintext of age file `data`, opened with a passphrase or age identities. KeyRejected if it does not."""
    try:
        return mdq.decrypt(data, passphrase=passphrase, identities=list(identities) or None)
    except (mdq.MdqError, ValueError) as e:
        raise KeyRejected(str(e)) from None


def age_encrypt(data: bytes, *, passphrase: str | None = None, recipients: Sequence[str] = ()) -> bytes:
    """`data` encrypted as an age file to a passphrase or to `age1...` recipients (exactly one of the two)."""
    if passphrase is not None:
        return mdq.encrypt(data, passphrase=passphrase, work_factor=REENCRYPT_WORK_FACTOR)
    return mdq.encrypt(data, recipients=list(recipients))


def age_recipients(identities: Sequence[str]) -> tuple[str, ...]:
    """The public `age1...` recipient of each identity (to encrypt again for the same key)."""
    return tuple(mdq.recipient_of(i) for i in identities)

@dataclass(frozen=True)
class OutlineBlock:
    """R15: one block of a source file (mdq's outline): lines 1-based and inclusive, offsets in code points, `end`
    exclusive and before the last line ending. `segments`: a paragraph's or heading's inline text per line."""

    kind: str
    start_line: int
    end_line: int
    start: int
    end: int
    segments: tuple[tuple[int, int], ...] = ()
    name: str | None = None
    attrs: tuple[tuple[str, str], ...] = ()
    parent: int | None = None


def outline(text: str) -> tuple[tuple[OutlineBlock, ...], Diagnostic | None]:
    """R15: the blocks of one file's text (nothing evaluated), or no blocks and the problem that stopped mdq (a
    container syntax error: the file is then edited in Source)."""
    try:
        blocks = mdq.outline(text)
    except mdq.MdqError as e:
        return (), _diagnostic(e)
    return tuple(OutlineBlock(b.kind, b.start_line, b.end_line, b.start, b.end, tuple(b.segments), b.name,
                              tuple(b.attrs), b.parent) for b in blocks), None


@dataclass(frozen=True)
class Citable:
    """R17.5: one bibliography entry a document can cite as `[@key]` (mdq's `BibEntry`)."""

    key: str
    type: str
    authors: tuple[tuple[str, str], ...]  # (family, given)
    et_al: bool
    year: str | None
    title: str | None
    container: str | None
    label: str  # what a citation shows before the year, e.g. "Knuth"


def bibliography(root: str | os.PathLike[str], path: str, package: Package | None = None,
                 text: str | None = None) -> tuple[tuple[Citable, ...], Diagnostic | None]:
    """R17.5: the entries of the bibliographies the document declares (offline; mdq reads only metadata files and
    the bibliographies). `text`: the document's text as it is being edited (a folder document only), so an unsaved
    `bibliography:` counts. A missing or malformed bibliography is the problem, with no entries."""
    entry, fs, prefix = _target(Path(root), path, package)
    if text is not None and package is None:
        fs = _Replaced(fs, {path: text.encode("utf-8")})
    try:
        found = mdq.bibliography(entry, fs)
    except mdq.MdqError as e:
        return (), _prefixed(_diagnostic(e), prefix)
    return tuple(Citable(e.key, e.type, tuple(e.authors), e.et_al, e.year, e.title, e.container, e.label)
                 for e in found), None


def _target(root: str | os.PathLike[str], path: str, package: Package | None) -> tuple[str, object, str]:
    """(entry, mdq file system, prefix): where mdq reads `path` from. In a package, the entry is the member and
    `prefix` (`<package>/`) is put back in front of the paths mdq reports."""
    if package is None:
        return path, mdq.DirectoryFS(Path(root)), ""
    member = package.member(path)
    if member is None:
        raise ValueError(f"{path!r} is not inside the package {package.path!r}")
    return member or package.entrypoint, package._fs, package.path + "/"


class _Replaced:
    """R12.3: the project's files as mdq reads them, except the ones in `files`, which are served from memory (an
    older version of the document). Any object with `read(path)` is an mdq file system; mdq still confines every
    other read to the root through DirectoryFS."""

    def __init__(self, base: object, files: Mapping[str, bytes]) -> None:
        self._base = base
        self._files = dict(files)

    def read(self, path: str) -> bytes | None:
        if path in self._files:
            return self._files[path]
        return self._base.read(path)  # type: ignore[attr-defined]


class _Recorded:
    """R13.4: an mdq file system that notes every path mdq asks for (found or not), then reads it from `base`."""

    def __init__(self, base: object) -> None:
        self._base = base
        self.paths: list[str] = []
        self.found: list[str] = []  # R14.9: the paths that were there

    def read(self, path: str) -> bytes | None:
        self.paths.append(path)
        data: bytes | None = self._base.read(path)  # type: ignore[attr-defined]
        if data is not None:
            self.found.append(path)
        return data


def _prefixed(d: Diagnostic, prefix: str) -> Diagnostic:
    if not prefix or d.path is None:
        return d
    return Diagnostic(d.code, d.message, prefix + d.path, d.line, d.column, d.severity, d.hint)


def compile_file(root: str | os.PathLike[str], path: str | PurePath, *, rich: bool = True,
                 inputs: Mapping[str, str] | None = None, observations: Sequence[Mapping[str, str]] = (),
                 valuation: str | None = None, show_calc: bool = False,
                 snapshot: Sequence[Mapping[str, object]] = (), package: Package | None = None,
                 replaced: Mapping[str, bytes] | None = None) -> Outcome:
    """Compile the document `path` (relative to `root`, `/`-separated) offline.

    `rich`: keep MDQ's rich constructs for the rich renderer (profile `rich`, when this mdq has it); False gives
    mdq's plain-Markdown fallbacks (profile `gfm`).
    `inputs`: values the user typed for the document's host-supplied variables, as text (R4); they are typed here
    from the declarations (a number becomes an exact Decimal). Unknown names and malformed values are reported.
    `observations` and `valuation`: exchange rates for `to <currency>` conversions (host/rates.py).
    `show_calc`: keep the ```calc blocks' source in the Markdown (the calc source toggle, R4.5).
    `snapshot`: recorded values of the document's sourced variables (host/snapshots.py, R5.2). Compiling never
    fetches: a sourced variable without an entry stops compiling (Outcome.needs_refresh says which).

    `package`: the opened package `path` is in (R6; host/packages.py finds and opens it). The package's own path
    compiles its entrypoint. mdq reads only the package's members then, never the folder around it; an encrypted
    package was unlocked by the user, which is the host's permission to show its plaintext (`allow_plaintext`).

    File access is confined to `root` by mdq itself: absolute paths, `..` escapes and symlinks leading out are
    reported as MDQ_SECURITY_DENIED. Problems in the document become diagnostics; only programming errors
    (a bad `root`, a wrong argument type) raise.

    `replaced` (R12.3): root-relative paths whose bytes are given here instead of read from disk: an older version
    of the document, rendered with the rest of the project as it is now. Not for package members (an older version
    of a package is opened as a package of its own).
    """
    root_path = Path(root)
    if not root_path.is_dir():
        raise ValueError(f"root is not a directory: {root_path}")
    if isinstance(path, PurePath):
        path = path.as_posix()
    if not isinstance(path, str):
        raise TypeError("path must be a str or a path")

    profile = RICH_PROFILE if rich and rich_profile_supported() else PROFILE
    entry, fs, prefix = _target(root_path, path, package)
    if replaced:
        if package is not None:
            raise ValueError("replaced files are for folder documents; open the older package instead")
        fs = _Replaced(fs, replaced)
    recorder = _Recorded(fs)
    if package is None:
        fs = recorder
    else:
        # A package stays mdq's own file system (mdq reads its manifest and checks its members), so it is not wrapped.
        # R14.9: a copy of it reads through the recorder instead, to know which members the document used.
        fs = copy.copy(fs)
        fs.read = recorder.read  # type: ignore[attr-defined]

    def read() -> tuple[str, ...]:
        if package is not None:
            return (package.path,)  # its members change only when the package file does
        return tuple(dict.fromkeys((entry, *recorder.paths)))

    def uses() -> tuple[str, ...]:
        return tuple(prefix + f for f in dict.fromkeys(recorder.found)
                     if f != entry and not f.startswith(".mdq-reader/"))

    declarations = _declarations(entry, fs)
    specs = _host_inputs(declarations, inputs or {})
    entries, unused = _usable_entries(declarations, snapshot)
    sources = _sources(declarations, entries)
    typed, problems = _typed_inputs(specs, inputs or {})
    if problems:
        return Outcome(None, problems, profile, inputs=specs, sources=sources, unused=unused, files=read(), uses=uses())
    try:
        result = mdq.compile(entry, fs, profile=profile, allow_plaintext=package is not None and package.encrypted, inputs=typed or None,
                             calc_blocks="keep" if show_calc else "remove",
                             observations=[dict(o) for o in observations] or None, valuation=valuation,
                             snapshot=[dict(e) for e in entries] or None)
    except mdq.MdqError as e:
        # Only document problems are caught: any other exception is a bug and should surface as a traceback.
        d = _prefixed(_diagnostic(e, bool(observations), bool(entries)), prefix)
        if d.hint == CHANGED_HINT:
            sources = tuple(_changed(s) if f"'{s.name}'" in d.message else s for s in sources)
        return Outcome(None, (d,), profile, inputs=specs, sources=sources, unused=unused, files=read(), uses=uses())
    return Outcome(result.markdown, (), profile, _data(result, prefix), specs, sources, unused, files=read(),
                   uses=uses())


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


@dataclass(frozen=True)
class RequestLayer:
    """One metadata file's network request, as mdq reads it (defaults filled in)."""

    file: str
    network: str  # none | optional | required
    hosts: tuple[str, ...] | None
    security_network: str  # request | none


@dataclass(frozen=True)
class PolicyView:
    """A document's network requests and the policy mdq would apply with the given trusted layers (R5.3)."""

    requests: tuple[RequestLayer, ...]
    requested_network: str  # none | optional | required, all files combined
    requested_hosts: tuple[str, ...] | None  # None = no file lists hosts
    effective: dict[str, object]  # network allow|deny, hosts, ports, limits, network_required


def document_policy(root: str | os.PathLike[str], path: str, host_layer: Mapping[str, object],
                    reader_layer: Mapping[str, object], package: Package | None = None,
                    text: str | None = None) -> PolicyView | Diagnostic:
    """What `path` asks for and what mdq would allow (offline: mdq.source_policy). A document whose requests are
    malformed gives the diagnostic instead (compiling reports the same problem). `text`: its unsaved text (R18.4)."""
    entry, fs, prefix = _target_text(root, path, package, text)
    try:
        p = mdq.source_policy(entry, fs, host_policy=dict(host_layer), library_policy=dict(reader_layer))
    except mdq.MdqError as e:
        return _prefixed(_diagnostic(e), prefix)
    return PolicyView(tuple(RequestLayer(prefix + r.file, r.network, r.hosts, r.security_network) for r in p.requests),
                      p.requested_network, p.requested_hosts, dict(p.effective))


def fetch_source(root: str | os.PathLike[str], path: str, name: str, *, transport: Callable[[dict], dict],
                 retrieved_at: str, host_layer: Mapping[str, object], reader_layer: Mapping[str, object],
                 headers: Mapping[str, str], package: Package | None = None,
                 text: str | None = None) -> dict[str, object] | Diagnostic:
    """One authorised retrieval of the sourced variable `name` (R5.4): mdq.test_source checks the policy (the two
    trusted layers and the document's requests), every DNS answer, the pinned address, limits and the value's type,
    and calls `transport` only if all of that allows it. Returns the snapshot entry, or what went wrong.
    `text`: the document's unsaved text (R18.4 Test a source); the entry is then shown, never recorded."""
    target, fs, prefix = _target_text(root, path, package, text)
    try:
        entry = mdq.test_source(target, fs, name=name, transport=transport,
                                retrieved_at=retrieved_at, host_policy=dict(host_layer),
                                library_policy=dict(reader_layer), headers=dict(headers))
    except mdq.MdqError as e:
        return _prefixed(_diagnostic(e), prefix)
    return dict(entry)


def unit_list() -> tuple[tuple[str, str, str], ...]:
    """R19.5: every unit of mdq's catalogue as (symbol, name, category), in catalogue order (unit autocomplete)."""
    return tuple((u.symbol, u.name, u.category) for u in _catalogue().units)


def unit_catalogue_version() -> str:
    """The version of the unit catalogue this mdq evaluates with, e.g. "0.1.0-draft"."""
    return _catalogue().version


def _declarations(path: str, fs: object) -> tuple[mdq.SourceDeclaration, ...]:
    """The document's declared variables (offline). If they cannot be read, compiling reports the same problem, so
    none are offered here."""
    try:
        return mdq.validate_sources(path, fs)
    except mdq.MdqError:
        return ()


def _host_inputs(declarations: tuple[mdq.SourceDeclaration, ...], given: Mapping[str, str]) -> tuple[InputSpec, ...]:
    """The document's host-supplied variables (declared with a type and no source)."""
    return tuple(InputSpec(d.name, d.type, d.unit, given.get(d.name) or None)
                 for d in declarations if d.source is None)


def _usable_entries(declarations: tuple[mdq.SourceDeclaration, ...], snapshot: Sequence[Mapping[str, object]]
                    ) -> tuple[tuple[Mapping[str, object], ...], tuple[str, ...]]:
    """Snapshot entries for variables the document still declares with a source, and the names of the others
    (left over from an earlier version of the document: mdq would refuse them, so they are left out and shown)."""
    sourced = {d.name for d in declarations if d.source is not None}
    used = tuple(e for e in snapshot if e.get("name") in sourced)
    unused = tuple(str(e.get("name")) for e in snapshot if e.get("name") not in sourced)
    return used, unused


def _sources(declarations: tuple[mdq.SourceDeclaration, ...], entries: tuple[Mapping[str, object], ...]
             ) -> tuple[SourceSpec, ...]:
    recorded = {e["name"]: e for e in entries}
    out = []
    for d in declarations:
        if d.source is None:
            continue
        e = recorded.get(d.name)
        host = urlsplit(d.url).hostname if d.url else None
        kind = str(d.source.get("kind") or "")
        out.append(SourceSpec(
            d.name, d.type, d.unit, d.url, host, kind if kind == "http" else f"reader:{d.source.get('reader')}",
            d.source.get("named"), "missing" if e is None else "recorded",
            None if e is None else _value_text(e["value"]), None if e is None else str(e["retrieved_at"])))
    return tuple(out)


def declared_sources(root: str | os.PathLike[str], path: str, package: Package | None = None,
                     text: str | None = None) -> tuple[SourceSpec, ...]:
    """The document's sourced variables (offline, nothing recorded looked at): what an approval covers. `text`: its
    unsaved text (R18.4)."""
    entry, fs, _ = _target_text(root, path, package, text)
    return _sources(_declarations(entry, fs), ())


def _changed(s: SourceSpec) -> SourceSpec:
    return SourceSpec(s.name, s.type, s.unit, s.url, s.host, s.kind, s.named, "changed", None, s.retrieved_at)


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


def _data(result: mdq.Result, prefix: str = "") -> DocumentData:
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
    blocks = tuple(CalcBlockData(prefix + b.path, b.line, b.source, tuple(CalcResult(
        r.name, r.line, r.column, r.type, decimal_text(r.value), r.unit,
        None if r.unit is None or cat.get(r.unit) is None else cat.get(r.unit).name,  # type: ignore[union-attr]
        r.currency, r.display,
        tuple(ObservationData(o.id, o.from_currency, o.to_currency, decimal_text(o.rate), o.observed_at,
                              o.provider, o.market) for o in r.observations),
    ) for r in b.results)) for b in result.calc)
    return DocumentData(document, variable_rows, t1 or t2, declared, blocks, cat.version)


def value_text(value: object) -> str:
    """A value from mdq as the page shows it: numbers exact, booleans as true or false."""
    return _value_text(value)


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
SNAPSHOT_HINT = ("Nothing has been fetched: opening a document never uses the network. Approve the document and "
                 "press Refresh under Sources to record its values.")
CHANGED_HINT = ("The document's source declaration changed since its value was recorded: press Refresh under "
                "Sources to record it again.")
BAD_SNAPSHOT_HINT = "Check the document's snapshot in .mdq-reader/snapshots/, or press Refresh to record it again."
CONVERSION_HINT = ("Currency conversions need an exchange rate observed at or before the valuation time: "
                   "add one to .mdq-reader/rates.json or pick another valuation time.")


def _diagnostic(e: mdq.MdqError, with_rates: bool = False, with_snapshot: bool = False) -> Diagnostic:
    message = str(e)
    hint = None
    if e.code == "MDQ_SOURCE_INVALID" and e.path is None and with_rates:
        hint = RATES_HINT  # mdq checked the observations we passed and refused one
    if e.code == "MDQ_SOURCE_INVALID" and e.path is None and with_snapshot and message.startswith("snapshot entry"):
        hint = BAD_SNAPSHOT_HINT  # mdq refused a recorded entry
    if e.code == "MDQ_SOURCE_UNRESOLVED" and message.startswith("no snapshot entry for"):
        hint = SNAPSHOT_HINT
    if e.code == "MDQ_SOURCE_UNRESOLVED" and message.endswith("does not match its declaration"):
        hint = CHANGED_HINT
    if e.code == "MDQ_SOURCE_UNRESOLVED" and ("exchange-rate observation" in message
                                              or "valuation timestamp" in message):
        hint = CONVERSION_HINT
    if e.code == "MDQ_SOURCE_UNRESOLVED" and "host-supplied variable" in message:
        hint = INPUT_HINT
    # A `..` path that leaves the root usually means the root is too narrow, not that the document is hostile.
    if e.code == "MDQ_SECURITY_DENIED" and message.endswith("leaves the root") and e.path is not None:
        hint = LEAVES_ROOT_HINT
    return Diagnostic(code=e.code, message=message, path=e.path, line=e.line, column=e.column, hint=hint)


# ---- R18 Properties and sources: one front-matter key at a time, through mdq's editor (mdq E8.1j) -------------


def metadata_kind(path: str) -> str:
    """How mdq reads the file's metadata: a metadata file is YAML throughout, anything else is a document whose
    metadata is its front matter."""
    return "yaml" if path.lower().endswith((".yaml", ".yml")) else "markdown"


def _json_safe(value: object) -> object:
    """mdq's metadata as JSON: numbers become their exact decimal text (never a float)."""
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def read_metadata(text: str, kind: str = "markdown") -> tuple[dict[str, object] | None, Diagnostic | None]:
    """R18.2: the metadata written in this one text (its front matter), as mdq reads it; `{}` when there is none.
    Numbers are decimal text. Invalid YAML is the problem (with its line), and no metadata."""
    try:
        meta = mdq.read_metadata(text, kind=kind)
    except mdq.MdqError as e:
        return None, _diagnostic(e)
    return dict(_json_safe(meta)), None  # type: ignore[call-overload]


def edit_metadata(text: str, op: str, key: Sequence[str], value: object = None, new_name: str | None = None,
                  kind: str = "markdown") -> tuple[str | None, Diagnostic | None]:
    """R18.1: `text` with ONE metadata key set, removed or renamed by mdq (every other byte stays: comments, order,
    quoting). The reader never writes YAML itself. A change mdq cannot make safely is the problem, and no text."""
    try:
        if op == "set":
            return mdq.set_metadata(text, tuple(key), value, kind=kind), None
        if op == "remove":
            return mdq.remove_metadata(text, tuple(key), kind=kind), None
        if op == "rename":
            if new_name is None:
                raise ValueError("rename needs a new name")
            return mdq.rename_metadata(text, tuple(key), new_name, kind=kind), None
    except mdq.MdqError as e:
        return None, _diagnostic(e)
    raise ValueError(f"unknown metadata operation {op!r}")


@dataclass(frozen=True)
class VariableUse:
    """R19.3: one place the text names a variable (mdq.variable_uses): `start`/`end` are code point offsets of the
    name as written (Python str indices), `line`/`column` 1-based. `kind`: text, attribute, condition, calc,
    calc_result or calc_local (see mdq)."""

    kind: str
    name: str
    start: int
    end: int
    line: int
    column: int


def variable_uses(text: str) -> tuple[tuple[VariableUse, ...], Diagnostic | None]:
    """R19.3: every use of a variable in this one text, found by mdq (the reader never scans `{{` or calc itself).
    A text mdq cannot read is the problem (with its line), and no uses: never a partial list."""
    try:
        found = mdq.variable_uses(text)
    except mdq.MdqError as e:
        return (), _diagnostic(e)
    return tuple(VariableUse(u.kind, u.name, u.start, u.end, u.line, u.column) for u in found), None


# R19.3: the kinds that name a document variable (not a calc result)
VARIABLE_KINDS = ("text", "attribute", "condition", "calc")


def uses_of(uses: Sequence[VariableUse], name: str) -> tuple[VariableUse, ...]:
    """The uses of the document variable `name` (a dotted `{{name.key}}` is a use of `name`)."""
    return tuple(u for u in uses if u.kind in VARIABLE_KINDS and (u.name == name or u.name.startswith(name + ".")))


RESERVED_NAMES = ("document", "calc")


def rename_variable(text: str, old: str, new: str, everywhere: bool = True) -> tuple[str | None, Diagnostic | None]:
    """R19.3: `text` with the variable `old` (declared under `variables:` in this text) renamed `new`: the declaration
    by mdq's front-matter editor and, with `everywhere`, every use mdq lists (the name as written, from the last to
    the first, so offsets stay right). Refused (no text, a problem) when mdq cannot list the uses, or when `new` is
    already a name here: a declared variable, a use, or a calc result (a calc line assigning it would capture the
    renamed uses)."""
    def refuse(message: str) -> tuple[None, Diagnostic]:
        return None, Diagnostic("MDQ_READER_RENAME", message)

    if new in RESERVED_NAMES:
        return refuse(f"{new} is reserved by MDQ (document.*, calc.*)")
    uses, problem = variable_uses(text)
    if problem is not None:
        return None, problem
    meta, problem = read_metadata(text)
    if problem is not None or meta is None:
        return None, problem
    declared = meta.get("variables")
    if not isinstance(declared, dict) or old not in declared:
        return refuse(f"{old} is not declared in this document's front matter")
    if new in declared:
        return refuse(f"There is already a variable named {new}")
    if uses_of(uses, new) or any(u.name == f"calc.{new}" for u in uses):
        return refuse(f"{new} is already used in this document: pick another name")
    out = text
    if everywhere:
        for u in sorted(uses_of(uses, old), key=lambda u: u.start, reverse=True):
            out = out[:u.start] + new + out[u.start + len(old):]
    return edit_metadata(out, "rename", ["variables", old], new_name=new)


@dataclass(frozen=True)
class SourceForm:
    """R18.3: one sourced variable as the Sources form shows it (mdq's declaration, checked offline)."""

    name: str
    type: str
    unit: str | None
    kind: str  # "http", or "reader:<id>"
    url: str | None  # as written (a template when `arguments` fill it in)
    format: str | None
    select: str | None
    named: str | None  # the named source under `sources:` it uses, if any
    arguments: dict[str, str]
    resolved_url: str | None  # the URL with its arguments filled in
    host: str | None


def source_forms(root: str | os.PathLike[str], path: str, package: Package | None = None,
                 text: str | None = None) -> tuple[tuple[SourceForm, ...], Diagnostic | None]:
    """R18.3: the document's sourced variables (offline: mdq.validate_sources), from every metadata file it has.
    `text`: the document's unsaved text (a folder document). A declaration mdq refuses is the problem."""
    entry, fs, prefix = _target_text(root, path, package, text)
    try:
        found = mdq.validate_sources(entry, fs)
    except mdq.MdqError as e:
        return (), _prefixed(_diagnostic(e), prefix)
    out = []
    for d in found:
        if d.source is None:
            continue
        s = d.source
        kind = str(s.get("kind") or "")
        out.append(SourceForm(
            d.name, d.type, d.unit, kind if kind == "http" else f"reader:{s.get('reader')}",
            s.get("url"), s.get("format"), s.get("select"), s.get("named"),
            {str(k): str(v) for k, v in (s.get("arguments") or {}).items()},
            d.url, urlsplit(d.url).hostname if d.url else None))
    return tuple(out), None


def _target_text(root: str | os.PathLike[str], path: str, package: Package | None, text: str | None
                 ) -> tuple[str, object, str]:
    """`_target`, with the document's unsaved `text` read instead of its file (folder documents only: a package
    member's draft is checked when saved)."""
    entry, fs, prefix = _target(root, path, package)
    if text is not None and package is None:
        fs = _Replaced(fs, {path: text.encode("utf-8")})
    return entry, fs, prefix
