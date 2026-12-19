"""The reader's HTTP API and page (R1.3, R1.4). One contract: a document path in, `{html, diagnostics}` out.

The frontend reaches it only through `static/api.js`, so the Tauri port (R7) swaps HTTP for `invoke` in one
file and keeps this contract.

Routes:
- `GET /` the page, `GET /static/...` its files (no token: they hold no document data).
- `POST /api/render`, `POST /api/source`, `GET /api/tree`, `GET /api/health`, `GET /api/units` (R19.5) (token required).
- `POST /api/variables/uses`, `POST /api/variables/rename`: a variable's uses and a rename, by mdq (R19.3).
- `GET /api/settings`, `PUT /api/settings`: the user's network policy (R5.1; token required).
- `GET /api/appearance`, `PUT /api/appearance`: Light, Dark or System (R10.2); `GET /` starts the page in it.
- `POST /api/permission`, `POST /api/revoke`: approve or withdraw a document's network request (R5.3).
- `POST /api/refresh`: the only route that uses the network, and only for an approved document (R5.4).
- `GET /api/audit`: the user's audit log of policy changes and network use (R5.5).
- `POST /api/package`: a package's files, for the Explorer (R6.8). A locked or broken package lists none.
- `POST /api/packages/members`: add a new file to a package (R6.9), checked by mdq before it is written.
- `POST /api/documents`, `GET /api/recent-documents`: a new document; the most recently changed ones (R13.6).
- `POST /api/files`, `POST /api/folders`: copy a dropped file (raw body) or create a dropped folder in the
  project (R9.5). Never overwrite: a taken name becomes "name 2".
- `POST /api/unlock`, `POST /api/lock`: give or forget the key of an encrypted package (R6.4); kept in memory only.
- R6: a document inside a `.mdq` package has the path `<package>/<member>` everywhere (render, source, /doc/,
  permission, refresh); the package's own path opens its entrypoint.
- `PUT /api/file`: save a file's new bytes (raw body) as a new version (R12.2); `base` is the hash the page
  loaded, and a file changed on disk since gets 409 and nothing is written.
- `POST /api/fingerprints`: the hash of each file asked for, to notice changes on disk (R13.4).
- `GET|PUT|DELETE /api/draft?path=`: the editor's unsaved text for a file (R13.3), kept beside the project; never
  the file itself.
- `GET /api/versions?path=`: the versions of the file a document is saved in (R12.3): the document itself, or
  the whole package it is in. `POST /api/render` with `version` renders one of them, read-only.
- `POST /api/versions/restore`: write an older version back as a new one (R12.5); nothing is deleted.
- `POST /api/versions/compare`: a line diff of two versions (R12.4); a package member by member.
- `POST /api/packages/share`: a copy of a package without its history, beside it (R14.3).
- `POST /api/packages/history/encrypt|unlock`: encrypt a plain package's history with its own passphrase, or give
  that passphrase (R14.5; memory only).
- `GET /doc/<path>` image files under the root, so documents can show their pictures (an <img> cannot send the
  token header; see DECISIONS.md R1.4).
"""
from __future__ import annotations

import posixpath
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, field_validator, model_validator

from mdq_reader import __version__
from mdq_reader.api.security import Guard
from mdq_reader.check import Checker, links_across
from mdq_reader.host import package_history
from mdq_reader.host.appearance import Appearance
from mdq_reader.host.audit import AuditLog
from mdq_reader.host.compare import TEXT_SUFFIXES, diff_files
from mdq_reader.host.diagnostics import Diagnostic
from mdq_reader.host.drafts import MAX_DRAFT_CHARS, DraftStore
from mdq_reader.host.files import (
    MAX_COPY_BYTES,
    CopyError,
    document_name,
    make_folder,
    new_document,
    recent_documents,
    save_file,
    skeleton,
)
from mdq_reader.host.manage import Moved, duplicate, move, rename, source_entry, trash
from mdq_reader.host.mdq_adapter import (
    RICH_PROFILE,
    KeyRejected,
    Outcome,
    OutlineBlock,
    Package,
    age_decrypt,
    age_encrypt,
    age_recipients,
    bibliography,
    check_policy_layer,
    compile_file,
    declared_sources,
    document_policy,
    edit_metadata,
    fetch_source,
    metadata_kind,
    outline,
    read_metadata,
    rename_variable,
    rich_profile_supported,
    source_forms,
    unit_catalogue_version,
    unit_list,
    value_text,
    variable_uses,
)
from mdq_reader.host.package_writer import (
    ENTRYPOINT,
    READER_DIR,
    PackageWriteError,
    add_member,
    is_encrypted,
    package_from_page,
    replace_member,
    rewrite,
    strip_reader_data,
)
from mdq_reader.host.packages import (
    MAX_PASSPHRASE,
    BadKey,
    Credential,
    Located,
    PackageStore,
    compile_document,
    compile_version,
    is_package_file,
    open_package,
    package_view,
    parse_identities,
)
from mdq_reader.host.permission import decide
from mdq_reader.host.policy import READER_POLICY, Settings, UserPolicy
from mdq_reader.host.project import SourceError, default_entry, list_documents, list_files, read_source
from mdq_reader.host.projects import list_projects
from mdq_reader.host.rates import choose_valuation, load_rates
from mdq_reader.host.snapshots import Snapshot, SnapshotError, load_snapshot, save_snapshot
from mdq_reader.host.transport import HttpsTransport
from mdq_reader.host.versions import MAX_SAVE_BYTES, Version, VersionError, VersionStore, sha256
from mdq_reader.host.watch import Fingerprints
from mdq_reader.render.html import render
from mdq_reader.render.sections import headings, section

__all__ = ["IMAGE_TYPES", "RenderRequest", "SettingsRequest", "SourceRequest", "create_app", "utc_now"]

STATIC_DIR = Path(str(files("mdq_reader") / "static"))

# Only these are served from the document root, so /doc/ cannot be used to read documents, data or keys.
IMAGE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".svg": "image/svg+xml",
}

# A document's image is shown inside <img>, where scripts never run. If someone opens it directly (an SVG can
# hold scripts), `sandbox` and `default-src 'none'` still stop anything from running or loading.
_FILE_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"}


class SourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str  # root-relative, `/`-separated




class BlocksRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R15.1: the file the text belongs to (root-relative; links and images in it are resolved from there)
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    # the editor's text, as it is now (unsaved edits included); nothing is written
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)]
    mode: Literal["rich", "plain"] = "rich"


class BibliographyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R17.5: the document whose bibliography is listed (root-relative), and its text as being edited (optional)
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)] | None = None


class EmbedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R17.6: the embedded document (root-relative) and the heading named by the embed (None: the whole document)
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    heading: Annotated[str, StringConstraints(max_length=1000)] | None = None
    # R17.13: the embedded file's unsaved text, when the page is editing it (its draft); nothing is written
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)] | None = None


# R18: a metadata value as the Properties and Sources panels send it: text, true/false, null, whole numbers, and lists
# and mappings of those. Never a float (a binary fraction is not what the user typed): a number with a fraction is
# sent as text.
MAX_META_DEPTH = 8
MAX_META_ITEMS = 500


def _meta_value(value: object, depth: int = 0, count: list[int] | None = None) -> object:
    count = [0] if count is None else count
    count[0] += 1
    if depth > MAX_META_DEPTH or count[0] > MAX_META_ITEMS:
        raise ValueError("the value is too large or nested too deeply")
    if value is None or isinstance(value, (bool, str)):
        if isinstance(value, str) and len(value) > 10_000:
            raise ValueError("a text value is longer than 10000 characters")
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, list):
        return [_meta_value(v, depth + 1, count) for v in value]
    if isinstance(value, dict):
        return {str(k): _meta_value(v, depth + 1, count) for k, v in value.items()}
    raise ValueError("metadata values are text, true/false, null, whole numbers, lists or mappings (no floats)")


MetaKey = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class MetadataRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R18.1: the document (root-relative) and its text as the editor has it now; None = the file on disk (read only)
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)] | None = None
    op: Literal["read", "set", "remove", "rename"] = "read"
    key: list[MetaKey] = Field(default_factory=list, max_length=8)  # a path of mapping keys from the top
    value: Any = None
    new_name: MetaKey | None = None
    # R19.1: the value is a decimal number typed as text ("2.5"), written as a YAML number, never as a float
    number: bool = False

    @field_validator("value")
    @classmethod
    def _value(cls, v: object) -> object:
        return _meta_value(v)

    @model_validator(mode="after")
    def _number(self) -> MetadataRequest:
        if self.number:
            if not isinstance(self.value, str) or not DECIMAL.fullmatch(self.value.strip()):
                raise ValueError("a number is decimal text like 12 or -0.5")
            self.value = Decimal(self.value.strip())
        return self


DECIMAL = re.compile(r"[+-]?(?:\d{1,30}(?:\.\d{0,30})?|\.\d{1,30})")  # R19.1: a number as the panel sends it


# R18.3: a value of each type, standing in for a sourced value when asking whether a variable is used
STAND_INS = {"number": "1", "string": "x", "boolean": "true", "date": "2000-01-01"}


def _stand_in_sources(text: str, kind: str, stand_ins: dict[str, str]) -> str | None:
    """`text` with every sourced variable it declares turned into an input (its `source` and `arguments` removed by
    mdq), each given a stand-in value in `stand_ins`, as is every input it declares (the user's values win). None if
    mdq cannot read or change it."""
    meta, _ = read_metadata(text, kind)
    variables = meta.get("variables") if isinstance(meta, dict) else None
    for name, spec in (variables.items() if isinstance(variables, dict) else ()):
        if not isinstance(spec, dict):
            continue
        if "source" not in spec:  # R18.9: an input the user has not typed yet must not hide the answer either
            if "type" in spec:
                stand_ins[name] = STAND_INS.get(str(spec.get("type")), "1")
            continue
        for key in ("source", "arguments"):
            if key in spec:
                text, _ = edit_metadata(text, "remove", ["variables", name, key], kind=kind)
                if text is None:
                    return None
        stand_ins[name] = STAND_INS.get(str(spec.get("type")), "1")
    return text


class SourceTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R18.4: test the sourced variable `name` of document `path`, as its text is now (`text`: unsaved edits)
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    name: MetaKey
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)] | None = None


class UsesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R19.3: the document (root-relative) and its text as the editor has it now
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)]


VariableName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")]


class RenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R19.3: rename the variable `name` declared in `text` to `new_name`; `everywhere`: every use too (else only the
    # declaration, and the old uses become mdq's problems)
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)]
    name: VariableName
    new_name: VariableName
    everywhere: StrictBool = True


class SourceUseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R18.3: would removing the sourced variable `name` break the document? (asked before Remove)
    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    name: MetaKey
    text: Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)]
    inputs: dict[Annotated[str, StringConstraints(max_length=200)], Annotated[str, StringConstraints(max_length=10_000)]] = Field(
        default_factory=dict, max_length=200)


class FingerprintsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # R13.4: the files to check (root-relative); at most 200, as many as one page watches
    paths: list[Annotated[str, StringConstraints(min_length=1, max_length=1024)]] = Field(max_length=200)


class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Root-relative, `/`-separated. Omitted: the document the server was launched with (if any).
    path: str | None = None
    # "rich" (R3): MDQ's rich constructs rendered as such; "plain": mdq's plain-Markdown fallbacks.
    mode: Literal["rich", "plain"] = "rich"
    # R4: values for the document's host-supplied variables, always as text (numbers are typed as exact decimals
    # by the adapter, never parsed as floats); "" = not supplied.
    inputs: dict[str, Annotated[str, StringConstraints(max_length=10_000)]] = Field(default_factory=dict,
                                                                                    max_length=200)
    # Valuation time for currency conversions; None = the latest observation in .mdq-reader/rates.json.
    valuation: Annotated[str, StringConstraints(max_length=64)] | None = None
    # Keep the ```calc blocks' source in the document (calc source toggle, R4.5).
    show_calc: StrictBool = False
    # R12.3: render an older version of the document ("original", "v0001", ...), read-only; None = as it is now.
    version: Annotated[str, StringConstraints(pattern=r"^(project:)?(original|v\d{4})$")] | None = None
    # R13.2: unsaved editor text, {root-relative path: text}, compiled instead of the files on disk (live preview).
    # Nothing is written. Only files of their own under the root (not in a package, not in .mdq-reader/).
    drafts: dict[Annotated[str, StringConstraints(min_length=1, max_length=1024)],
                 Annotated[str, StringConstraints(max_length=MAX_DRAFT_CHARS)]] = Field(default_factory=dict,
                                                                                        max_length=20)


Host = Annotated[str, StringConstraints(min_length=1, max_length=253)]


class SettingsRequest(BaseModel):
    """The user's network settings (R5.1), as the Settings view sends them."""

    model_config = ConfigDict(extra="forbid")

    network: Literal["off", "on"]
    trusted_hosts: list[Host] = Field(default_factory=list, max_length=256)
    timeout: Annotated[int, Field(strict=True, ge=1, le=3600)] = 10
    max_bytes: Annotated[int, Field(strict=True, ge=1, le=1 << 30)] = 1 << 20


class AppearanceRequest(BaseModel):
    """R10.2: the theme chosen in Settings."""

    model_config = ConfigDict(extra="forbid")

    theme: Literal["system", "light", "dark"]


class PermissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str  # root-relative document
    allow: StrictBool  # True: approve the hosts the document's sources use; False: withdraw the approval


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str  # root-relative document


class UnlockRequest(BaseModel):
    """A key for an encrypted package (R6.4): a passphrase or age identities (exactly one of them)."""

    model_config = ConfigDict(extra="forbid")

    path: str  # the package, or any document in it
    passphrase: Annotated[str, StringConstraints(min_length=1, max_length=MAX_PASSPHRASE)] | None = None
    identity: Annotated[str, StringConstraints(min_length=1, max_length=64 * 1024)] | None = None

    def __repr__(self) -> str:  # never print a key
        return f"UnlockRequest(path={self.path!r})"

    __str__ = __repr__


class LockRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str


# R14: a package member's versions are in the package; "project:<id>" names a whole-package version saved in the
# project folder (R12/R13, before the package kept its own history)
VersionId = Annotated[str, StringConstraints(pattern=r"^(current|(project:)?(original|v\d{4}))$")]


class CompareRequest(BaseModel):
    """R12.4: two versions of the file `path` is saved in; "current" is the file as it is now."""

    model_config = ConfigDict(extra="forbid")

    path: str
    a: VersionId  # the older one, shown as removed lines
    b: VersionId  # the newer one, shown as added lines


class HistoryKeyRequest(BaseModel):
    """R14.5: the passphrase of a package's encrypted history: to encrypt it (`base`: the package's hash as the page
    saw it) or to unlock it (no `base`)."""

    model_config = ConfigDict(extra="forbid")

    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    passphrase: Annotated[str, StringConstraints(min_length=1, max_length=MAX_PASSPHRASE)]
    base: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None

    def __repr__(self) -> str:  # never print a key
        return f"HistoryKeyRequest(path={self.path!r})"


class ManageRequest(BaseModel):
    """R20.5, R20.6: change the file or folder `path` from the Explorer: a new `name` (rename) or a `folder` to
    move into ("" = the project's top)."""

    model_config = ConfigDict(extra="forbid")

    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    name: Annotated[str, StringConstraints(max_length=255)] | None = None
    folder: Annotated[str, StringConstraints(max_length=1024)] | None = None


class NewMemberRequest(BaseModel):
    """R6.9: a new file `name` (`/` makes folders) in the package `path` (or the package a document is in)."""

    model_config = ConfigDict(extra="forbid")

    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=255)]


class ShareRequest(BaseModel):
    """R14.3: a package (or any document in it) to copy without its history."""

    model_config = ConfigDict(extra="forbid")

    path: Annotated[str, StringConstraints(min_length=1, max_length=1024)]


class RestoreRequest(BaseModel):
    """R12.5: write an older version back as a new version."""

    model_config = ConfigDict(extra="forbid")

    path: str
    version: Annotated[str, StringConstraints(pattern=r"^(project:)?(original|v\d{4})$")]
    base: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]  # the file's hash as the page last saw it


class RevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document: str  # as listed by GET /api/settings (`grants[].document`)


def utc_now() -> str:
    """The time a value is retrieved or a choice is made, as mdq wants it (`YYYY-MM-DDTHH:MM:SSZ`). The reader is
    the host, so it may read the clock; mdq never does (F19)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


MAX_BLOCKS = 5_000  # R15.1: a longer file is edited in Source (each block is rendered on its own)


def _image_base(doc_path: str) -> str:
    """The /doc/ URL of the folder holding `doc_path`, ending in `/`."""
    folder = posixpath.dirname(posixpath.normpath(doc_path)).strip("/")
    return "/doc/" + (quote(folder) + "/" if folder and folder != "." else "")


def _sources_answer(outcome: Outcome, snapshot: Snapshot | None, fetched: set[tuple[str, str]]) -> dict[str, object]:
    """What the page's Sources section shows (R5.2): the sourced variables and the project's snapshot. R5.5:
    `fetched_here` says a recorded value was fetched by a Refresh on this computer (it is in the audit log); other
    recorded values came with the project."""
    recorded = {e["name"]: (str(e["source"]["key"]), str(e["retrieved_at"]))  # type: ignore[index]
                for e in (snapshot.entries if snapshot else ())}
    return {
        "declared": [{**asdict(s), "fetched_here": s.status == "recorded" and recorded.get(s.name) in fetched}
                     for s in outcome.sources],
        "snapshot": None if snapshot is None else {"path": snapshot.path, "exists": snapshot.exists,
                                                   "refreshed_at": snapshot.refreshed_at},
        "unused": list(outcome.unused),
    }


def _clean_relative(rel: str) -> str | None:
    """`rel` as mdq names files (`/`-separated, no `.` parts), or None if it has `..`, is absolute or empty."""
    if "\0" in rel or "\\" in rel or rel.startswith("/"):
        return None
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def _inside(root: Path, rel: str) -> bool:
    """True if root-relative `rel` resolves (symlinks and `..` followed) to a place under `root`."""
    return (root / rel).resolve().is_relative_to(root)


USER_AGENT = f"mdq-reader/{__version__}"
# R6.9: the endings a new package file may have; another name gets `.md` (the reader shows these: documents, text)
MEMBER_SUFFIXES = (".md", ".mdq", ".yaml", ".yml", ".json", ".bib", ".csv", ".tsv", ".txt", ".toml")



# R16.1 callouts: a quote whose first line is `> [!TYPE]` alone (GitHub's alerts, spec 7)
# R17.6: a block that is only an embed, `![[target]]`, or only a table of contents, `[[toc]]`
_EMBED = re.compile(r"[ \t]{0,3}!\[\[([^\]\n]{1,1000})\]\][ \t]*")
_TOC = re.compile(r"[ \t]{0,3}\[\[toc\]\][ \t]*")

# R17.4: a footnote definition line, `[^id]: text` (CommonMark's link-label rules are wider; this is what the reader
# offers and what mdq's own footnote ids look like: no spaces or brackets)
_NOTE = re.compile(r" {0,3}\[\^([^\]\s]{1,100})\]:[ \t]?(.*)$")


def _notes(own: str, first_line: int, path: str, rich: bool) -> list[dict[str, object]] | None:
    """R17.4: a paragraph that starts with a footnote definition: each definition in it (consecutive definitions are
    one paragraph in the outline) with its id, its lines and its text rendered. None when it is not one."""
    lines = own.split("\n")
    if not _NOTE.match(lines[0]):
        return None
    notes: list[dict[str, object]] = []
    body: list[str] = []
    for i, line in enumerate(lines):
        m = _NOTE.match(line)
        if m:
            if notes:
                notes[-1]["html"] = render("\n".join(body), document=path, rich=rich)
            notes.append({"id": m.group(1), "start_line": first_line + i, "end_line": first_line + i, "html": ""})
            body = [m.group(2)]
        else:
            notes[-1]["end_line"] = first_line + i
            body.append(line[4:] if line.startswith("    ") else line.lstrip(" \t"))
    notes[-1]["html"] = render("\n".join(body), document=path, rich=rich)
    return notes


_CALLOUT = re.compile(r" {0,3}> ?\[!(note|tip|important|warning|caution)\][ \t]*\r?$", re.IGNORECASE)
_QUOTED = re.compile(r" {0,3}>")


class _Callouts:
    """Which outline blocks make a callout: `end[i]` its last line and `kind[i]` its type (upper case) for the block
    `i` it starts with, `last[i]` the last block in it, and `joined` the blocks inside it after the first."""

    def __init__(self) -> None:
        self.end: dict[int, int] = {}
        self.kind: dict[int, str] = {}
        self.last: dict[int, int] = {}
        self.joined: set[int] = set()


def _callouts(found: tuple[OutlineBlock, ...], lines: list[str]) -> _Callouts:
    """R16.1: mdq's outline has no callout kind: it gives each paragraph or list item of a callout as its own block.
    A callout starts with a block whose first line is the marker (so never inside code: the outline says where
    blocks start) and runs over the `>` lines right after it, and over any block that starts on them, with the same
    parent. Those blocks become one."""
    out = _Callouts()
    i = 0
    while i < len(found):
        b = found[i]
        m = _CALLOUT.match(lines[b.start_line - 1]) if b.kind == "paragraph" else None
        if m is None:
            i += 1
            continue
        end = b.end_line
        j = i + 1
        while True:
            while end < len(lines) and _QUOTED.match(lines[end]):
                end += 1  # lines[end] is line end + 1
            if j < len(found) and found[j].parent == b.parent and found[j].start_line <= end \
                    and found[j].kind not in ("container", "front_matter"):
                end = max(end, found[j].end_line)
                out.joined.add(j)
                j += 1
                continue
            break
        out.end[i], out.kind[i], out.last[i] = end, m.group(1).upper(), j - 1
        i = j
    return out

def create_app(root: Path, entry: str | None, guard: Guard, *, user: UserPolicy | None = None,
               clock: Callable[[], str] = utc_now, transport: Callable[[dict], dict] | None = None,
               desktop: bool = False) -> FastAPI:
    """An app serving documents under `root`; `entry` is the launch document (root-relative), or None when a
    folder was opened that has no index document (the page then asks the user to pick one).

    `user` holds the user's network settings and approvals (R5); None keeps them in memory only, with the network
    off. `clock` gives the current time for approvals and retrievals (tests pass a fixed one). `transport` is used by
    Refresh only (default: HTTPS from this machine, host/transport.py); opening a document never calls it.
    `desktop`: started by the desktop app (the sidecar), which can switch projects for the page (R9.3)."""
    user = UserPolicy(None) if user is None else user
    audit = AuditLog(user.folder)  # beside the settings: the user's, never the project's (R5.5)
    transport = HttpsTransport() if transport is None else transport
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"root is not a directory: {root}")
    store = PackageStore(root)  # R6: packages opened once and kept while unchanged
    versions = VersionStore(root, clock)  # R12: the only way the reader writes a file's content
    drafts = DraftStore(versions, clock, store.locate)  # R13.3: unsaved editor text, never the file
    fingerprints = Fingerprints(store)  # R13.4: has a file changed on disk?

    # No /docs, /redoc or /openapi.json: nothing is exposed beyond the routes below.
    app = FastAPI(title="mdq-reader", docs_url=None, redoc_url=None, openapi_url=None)
    app.middleware("http")(guard.middleware)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        """422 in the page's error shape, WITHOUT the values sent: FastAPI's default answer echoes them, and a
        request may carry a passphrase or an age identity (R6.4)."""
        where = "; ".join(f"{'.'.join(str(x) for x in e.get('loc', ())[1:]) or 'body'}: {e.get('msg', 'invalid')}"
                          for e in exc.errors()[:5])
        return JSONResponse({"error": {"code": "MDQ_READER_BAD_REQUEST", "message": where}}, status_code=422)

    appearance = Appearance(user.folder)  # R10.2

    @app.get("/", include_in_schema=False)
    def index() -> Response:
        # R10.2: the page starts in the chosen theme (no white flash before the first request). `theme.js` turns
        # "system" into light or dark before the first paint. The value is one of three fixed words.
        page = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        html = page.replace('<html lang="en">', f'<html lang="en" data-theme-choice="{appearance.load()}">', 1)
        return Response(html, media_type="text/html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)  # no icon yet; answers the browser's automatic request quietly

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {"ok": True, "version": __version__, "entry": entry, "rich_profile": rich_profile_supported(),
                "unit_catalogue": unit_catalogue_version()}

    @app.get("/api/units")
    def units() -> dict[str, object]:
        """R19.5: mdq's unit catalogue, for unit autocomplete (calc editor, Variables panel)."""
        return {"version": unit_catalogue_version(),
                "units": [{"symbol": s, "name": n, "category": c} for s, n, c in unit_list()]}

    @app.post("/api/render")
    def render_document(req: RenderRequest) -> dict[str, object]:
        result = _render_document(req)
        # `mode` as asked; `rich_profile`: mdq kept the rich constructs (False: this mdq has no `rich` profile, or
        # plain mode), so the page can say why callouts and details look plain.
        return {**result, "mode": req.mode, "rich_profile": result.pop("profile", None) == RICH_PROFILE}

    def _draft_path(name: str) -> str | None:
        """R13.2: the root-relative path a draft stands in for, or None if it may not stand in for anything."""
        clean = _clean_relative(name)
        if clean is None or clean.split("/")[0] == ".mdq-reader":
            return None
        where = store.locate(clean)
        if where.package is not None:
            return clean if where.member else None  # R13.7: a member of a package (not the package itself)
        return clean if _inside(root, clean) else None

    def _package_zip(package: str) -> tuple[bytes, bytes, Callable[[bytes], bytes]]:
        """R14.4: (the package file's bytes, its ZIP archive, how to turn a new archive back into the file). A plain
        package is its own archive. An encrypted one is decrypted with the key the user gave (kept in memory, R6.4)
        and encrypted again to the same key: the same passphrase, or the recipients of the same identities."""
        data = versions.current(package)
        if not is_encrypted(data):
            return data, data, lambda new: new
        cred = store.credential(package)
        if cred is None:
            raise VersionError("MDQ_READER_LOCKED", "the package is encrypted: unlock it first (Package, on the right)",
                               status=423)
        try:
            inner = age_decrypt(data, passphrase=cred.passphrase, identities=cred.identities)
        except KeyRejected as e:
            raise VersionError("MDQ_READER_LOCKED", f"the key no longer opens the package: {e}", status=423) from None
        if cred.passphrase is not None:
            passphrase = cred.passphrase
            return data, inner, lambda new: age_encrypt(new, passphrase=passphrase)
        recipients = age_recipients(cred.identities)
        return data, inner, lambda new: age_encrypt(new, recipients=recipients)

    def _package_with(package: str | None, members: dict[str, bytes]) -> bytes | Diagnostic:
        """R13.7: the bytes of `package` with `members` (root-relative member paths) replaced, checked by mdq."""
        if package is None or any(not d.startswith(package + "/") for d in members):
            return Diagnostic("MDQ_READER_BAD_DRAFT", "unsaved text of a package member only previews in its own "
                              "package", path=package)
        try:
            _, data, _ = _package_zip(package)  # R14.4: an encrypted package is previewed from its archive
            for name, content in members.items():
                data = replace_member(data, name[len(package) + 1:], content)
        except (VersionError, PackageWriteError) as e:
            return Diagnostic(getattr(e, "code", "MDQ_READER_BAD_DRAFT"), f"no live preview: {e}", path=package)
        return data

    def _save_member(path: str, content: bytes, base: str, note: str) -> tuple[str, Version]:
        """R13.7: save `content` as the member `path` of its package: the whole package, written again with that
        member replaced, checked by mdq (it must open, and the member must read back as written). R14: the save is
        recorded in the package's own history (`.mdq-reader/history/<member>.json` inside it), and the package file
        is written without a new version in the project folder (which keeps only its original). Returns the
        package's new hash and the member's new version. 409 if the package changed since `base`."""
        where = store.locate(path)
        package, member = where.package, where.member
        if package is None or not member or member.startswith(READER_DIR):
            raise VersionError("MDQ_READER_NOT_SAVED", f"not a member of a package: {path}", status=403)
        data, archive, seal = _package_zip(package)  # R14.4: an encrypted package is rewritten decrypted
        if sha256(data) != base:
            raise VersionError("MDQ_READER_CHANGED_ON_DISK",
                               f"{package} has changed on disk since it was opened: nothing was written",
                               status=409, current=sha256(data))
        opened = open_package(package, archive)
        if isinstance(opened, Diagnostic):
            raise VersionError("MDQ_READER_NOT_SAVED", f"the package cannot be saved: {opened.message}", status=403)
        current = opened.read(member)
        if current is None:
            raise VersionError("MDQ_READER_NOT_FOUND", f"no member {member} in the package", status=404)
        histories = _histories(package, opened)  # R14.5: a sealed history must be unlocked first (423)
        entries, version = package_history.record(
            package_history.load(opened.read if histories is None else histories, member), member, current, content,
            note, utc_now)
        dumped = package_history.dump(member, entries)
        if histories is None:
            changes = {member: content, package_history.history_member(member): dumped}
        else:
            histories[package_history.history_member(member)] = dumped
            key = _history_key(package)
            assert key is not None  # _histories checked it
            changes = {member: content, package_history.SEALED: package_history.seal(
                {n[len(package_history.HISTORY_DIR):-len(".json")]: b for n, b in histories.items()}, key)}
        try:
            archive = rewrite(archive, changes)
        except PackageWriteError as e:
            raise VersionError(e.code, str(e), status=403 if e.code == "MDQ_READER_NOT_SAVED" else 400) from None
        new = seal(archive)
        cred = store.credential(package) if new is not archive else None
        # mdq must open what is written, as it will be read: an encrypted package with the user's key
        checked = open_package(package, new, passphrase=cred.passphrase if cred else None,
                               identities=cred.identities if cred else ())
        if isinstance(checked, Diagnostic):
            raise VersionError("MDQ_READER_BAD_PACKAGE", f"mdq would not open the saved package: {checked.message}",
                               status=400)
        if checked.read(member) != content:
            raise VersionError("MDQ_READER_BAD_PACKAGE", "the member did not read back as written", status=400)
        return versions.write(package, new, base=base), version

    def _render_document(req: RenderRequest) -> dict[str, object]:
        rich = req.mode == "rich"
        path = entry if req.path is None else req.path
        if path is not None and path.endswith("/") and store.locate(path.rstrip("/")) == Located(path.rstrip("/")):
            path = path.rstrip("/")  # `report.mdq/` is the package itself: its entrypoint, like a folder's index
        if path is not None and (path == "" or path.endswith("/")):
            # A link to a folder (`guides/`) opens its index document.
            folder = path.strip("/")
            index = default_entry(root, folder) if (root / folder).is_dir() and _inside(root, folder) else None
            if index is None:
                return {"path": path, "html": "", "diagnostics": [asdict(Diagnostic(
                    "MDQ_READER_NO_INDEX", "this folder has no index document (index.mdq, index.md, README.md...)",
                    path=path))]}
            path = index
        if path is None:
            return {"path": None, "html": "", "diagnostics": []}
        path = store.canonical(path)  # R6: a package opens its entrypoint, `report.mdq/document.md`
        # R4: exchange rates are read fresh for every render (the file may have changed), like the documents.
        rates = load_rates(root)
        valuation, valuation_problem = choose_valuation(rates, req.valuation)
        # R5.2: recorded source values are replayed offline; opening a document never fetches anything.
        snapshot = load_snapshot(root, path) if _inside(root, path) else None
        notes = tuple(d for d in (rates.problem, valuation_problem, snapshot and snapshot.problem) if d is not None)
        options: dict[str, object] = {
            "rich": rich, "inputs": req.inputs, "observations": rates.observations, "valuation": valuation.value,
            "show_calc": req.show_calc, "snapshot": snapshot.entries if snapshot else ()}
        shown_version = None
        if req.version is None and req.drafts:
            # R13.2: the editor's unsaved text instead of the files on disk (live preview); nothing is written
            drafts: dict[str, bytes] = {}
            for name, text in req.drafts.items():
                clean = _draft_path(name)
                if clean is None:
                    return {"path": path, "html": "", "diagnostics": [asdict(Diagnostic(
                        "MDQ_READER_BAD_DRAFT", "unsaved text can only stand in for a file of its own under the "
                        "opened folder", path=name))]}
                drafts[clean] = text.encode("utf-8")
            package = store.locate(path).package
            if package is not None or any(store.locate(d).package is not None for d in drafts):
                # R13.7: the package with the unsaved members in it, built in memory and compiled like a version
                built = _package_with(package, drafts)
                if isinstance(built, Diagnostic):
                    return {"path": path, "html": "", "diagnostics": [asdict(built)]}
                _, outcome = compile_version(store, path, built, **options)
            else:
                _, outcome = compile_document(store, path, replaced=drafts, **options)
        elif req.version is None:
            _, outcome = compile_document(store, path, **options)  # mdq confines it to `root`
        else:
            # R12.3: an older version, read-only: the bytes come from the version store (checked against their
            # hash), the rest of the project as it is now.
            file = _versioned_file(path)
            asked = store.locate((req.path or "").rstrip("/"))
            # the package's own path (not one of its members) shows a whole-package version (R12)
            whole = asked.package is not None and asked.member == ""
            inside = None if whole else _member_of(path)
            try:
                if inside is not None and not req.version.startswith("project:"):
                    # R14.2: the member as it was, in the package as it is now
                    member_old, shown_version = _member_version(*inside, req.version)
                    _, current, _ = _package_zip(inside[0])
                    try:
                        old = rewrite(current, {inside[1]: member_old})
                    except PackageWriteError as e:
                        raise VersionError(e.code, str(e), status=409) from None
                elif inside is not None or whole or not req.version.startswith("project:"):
                    vid = req.version.removeprefix("project:")
                    old = versions.read(file, vid)
                    v = next(v for v in versions.history(file).versions if v.id == vid)
                    shown_version = _version_answer(v) if inside is None else {
                        **_version_answer(v), "id": req.version, "label": _project_label(v)}
                else:
                    raise VersionError("MDQ_READER_NO_VERSION", "not a version of this file", status=404)
            except VersionError as e:
                return {"path": path, "html": "", "version": None, "diagnostics": [asdict(Diagnostic(
                    e.code, str(e), path=file, hint="The document as it is now is not affected."))]}
            _, outcome = compile_version(store, path, old, **options)
        view = package_view(store, path)
        data = {
            "package": None if view is None else asdict(view),  # R6.3: the Package section (manifest, members)
            "data": None if outcome.data is None else asdict(outcome.data),
            "inputs": [asdict(i) for i in outcome.inputs],
            # R4.8: inputs the document still needs before it can be shown (not a failure of the document)
            "needs_inputs": list(outcome.needs_inputs),
            "valuation": {"value": valuation.value, "default": valuation.is_default, "choices": list(valuation.choices),
                          "observations": len(rates.observations)},
            "unit_catalogue": unit_catalogue_version(),
            "show_calc": req.show_calc,
            "sources": _sources_answer(outcome, snapshot,
                                       audit.fetched(_document_key(path)) if outcome.sources else set()),
            "permission": _permission(path, outcome.sources),
            # R5.2: sourced values not recorded yet, when that is why the document cannot be shown
            "needs_refresh": list(outcome.needs_refresh),
            # R6.4: the document is in an encrypted package with no accepted key yet
            "needs_key": view is not None and view.state == "locked",
            "version": shown_version,  # R12.3: the older version shown, or None (the document as it is now)
            # R13.4: what to watch for changes on disk, with each file's hash now (the page's starting point)
            "files": {f: fingerprints.of(f) for f in outcome.files},
            "uses": list(outcome.uses),  # R14.9: the files it imports, embeds and reads data from
        }
        if outcome.markdown is None:
            return {"path": path, "html": "", "diagnostics": [asdict(d) for d in (*outcome.diagnostics, *notes)],
                    "profile": outcome.profile, **data}
        calc = outcome.data.calc if outcome.data is not None and req.show_calc else ()
        html = render(outcome.markdown, document=path, rich=rich, calc=calc)
        # Links and images that go nowhere become warnings (R2.5). A new Checker per request: files change.
        warnings = Checker(root, store).check(path, outcome.markdown)
        return {"path": path, "html": html,
                "diagnostics": [asdict(d) for d in (*outcome.diagnostics, *notes, *warnings)],
                "profile": outcome.profile, **data}

    @app.post("/api/source")
    def source(req: SourceRequest) -> dict[str, object]:
        """The text of a document or data file, for the source view. Problems are data, like /api/render."""
        try:
            src = read_source(root, req.path, store)
        except SourceError as e:
            return {"path": req.path, "text": None, "truncated": False,
                    "diagnostics": [asdict(Diagnostic(e.code, str(e), path=req.path))]}
        # R12.2: the hash of the whole file as it is now, which a save sends back (None: not saved on its own,
        # like a member of a package)
        where = store.locate(src.path)
        # R13.7: a member is saved in its package, so the hash a save sends back is the package's
        sha = versions.fingerprint(where.package if where.package is not None and where.member else src.path)
        # R13.1: may the editor change it? Only a whole, valid UTF-8 file; otherwise the editor shows it read-only
        # and says why.
        why = None
        opened = store.open(where.package) if where.package is not None else None
        if src.truncated:
            why = "the file is too big to edit here"
        elif not src.exact:
            why = "the file is not valid UTF-8 text: editing it would change bytes you cannot see"
        elif opened is not None and not isinstance(opened, Package):
            why = "the package cannot be opened" if where.package is None or not opened.hint else opened.hint
        elif where.member.startswith(READER_DIR):
            why = "this is the reader's own data (the package's history)"
        elif sha is None:
            why = "this file cannot be saved"
        # R14.4: an encrypted package is saved encrypted again, to the key the user unlocked it with
        warning = None
        cred = store.credential(where.package) if isinstance(opened, Package) and opened.encrypted else None
        if cred is not None and cred.passphrase is None:
            warning = ("Saving encrypts the package to your identity only: anyone else it was encrypted to will no "
                       "longer be able to open it.")
        return {"path": src.path, "text": src.text, "truncated": src.truncated, "diagnostics": [],
                "sha256": sha, "editable": why is None, "read_only_reason": why, "save_warning": warning}

    @app.post("/api/bibliography")
    def bibliography_list(req: BibliographyRequest) -> dict[str, object]:
        """R17.5: the entries the document can cite (the citation picker), from the bibliographies its metadata
        declares; with `text`, its unsaved text is the document. Read-only; a problem comes with no entries."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        path = store.canonical(req.path)
        entries, problem = bibliography(root, path, _package(path), req.text)
        return {"path": path, "entries": [asdict(e) for e in entries],
                "problem": asdict(problem) if problem else None}

    @app.post("/api/embed")
    def embed(req: EmbedRequest) -> dict[str, object]:
        """R17.6: what an embed shows and Unembed copies: the headings of document `path` (for the picker) and the exact
        source of the section under `heading` (the whole document without front matter when None), rendered too.
        Read-only. A heading the document does not have answers no text and the problem."""
        answer: dict[str, object] = {"path": req.path, "heading": req.heading, "headings": [], "text": None,
                                     "html": None, "problem": None}
        try:
            src = read_source(root, req.path, store)
        except SourceError as e:
            answer["problem"] = asdict(Diagnostic(e.code, str(e), path=req.path))
            return answer
        answer["path"] = src.path
        if req.text is not None:  # R17.13: as the page has it (the file exists: read_source checked it)
            src = replace(src, text=req.text, truncated=False, exact=True)
        if src.truncated or not src.exact:
            answer["problem"] = asdict(Diagnostic("MDQ_READER_NOT_TEXT", "this file cannot be embedded here (too big or "
                                                  "not UTF-8 text)", path=src.path))
            return answer
        text = src.text.replace("\r\n", "\n")
        found, problem = outline(text)
        if problem is not None:
            answer["problem"] = asdict(problem)
            return answer
        answer["headings"] = [{"level": h.level, "title": h.title, "anchor": h.anchor, "line": h.line}
                              for h in headings(text, found)]
        taken = section(text, found, req.heading)
        if taken is None:
            answer["problem"] = asdict(Diagnostic("MDQ_READER_NO_HEADING", f"{src.path} has no heading "
                                                  f"{req.heading!r}", path=src.path))
            return answer
        answer["text"] = taken
        answer["html"] = render(taken, document=src.path, rich=True)
        return answer

    @app.post("/api/blocks")
    def blocks(req: BlocksRequest) -> dict[str, object]:
        """R15.1: the block surface of one file's text: mdq's outline, each block with its own lines rendered (and
        sanitised) as HTML. Nothing is compiled or evaluated: variables show as written. A text mdq cannot outline
        answers no blocks and the problem (the page then edits it in Source)."""
        found, problem = outline(req.text)
        if problem is None and len(found) > MAX_BLOCKS:
            problem = Diagnostic("MDQ_READER_TOO_MANY_BLOCKS", f"more than {MAX_BLOCKS} blocks",
                                 path=req.path, hint="Edit it in Source.")
        if problem is not None:
            return {"path": req.path, "blocks": [], "problem": asdict(problem)}
        lines = req.text.split("\n")
        rich = req.mode == "rich"
        answer = []
        callouts = _callouts(found, lines)  # R16.1
        for i, b in enumerate(found):
            if i in callouts.joined:
                continue  # inside a callout, shown as part of it
            end_line = callouts.end.get(i, b.end_line)
            own = "\n".join(line.removesuffix("\r") for line in lines[b.start_line - 1:end_line])
            # front matter is shown as its source; a container frames its children (rendered one by one)
            html = None if b.kind in ("front_matter", "container") else render(own, document=req.path, rich=rich)
            kind, name = ("callout", callouts.kind[i]) if i in callouts.end else (b.kind, b.name)
            notes = _notes(own, b.start_line, req.path, rich) if b.kind == "paragraph" and i not in callouts.end else None
            if notes is not None:  # R17.4: footnote definitions, shown as notes
                kind, name, html = "footnote", str(notes[0]["id"]), None
            elif b.kind == "paragraph" and (embed := _EMBED.fullmatch(own)):  # R17.6: a card
                kind, name, html = "embed", embed.group(1), None
            elif b.kind == "paragraph" and _TOC.fullmatch(own):
                kind, name, html = "toc", None, None
            answer.append({"id": i, "kind": kind, "start_line": b.start_line, "end_line": end_line,
                           "start": b.start, "end": found[callouts.last.get(i, i)].end, "parent": b.parent,
                           "name": name,
                           # R15.5: spaces before the first line (a nested list item is drawn indented)
                           "indent": len(own) - len(own.lstrip(" ")),
                           "attrs": [list(a) for a in b.attrs],
                           "source": own if b.kind == "front_matter" else None, "html": html,
                           "notes": notes})
        return {"path": req.path, "blocks": answer, "problem": None}

    def _version_answer(v: Version) -> dict[str, object]:
        return {**asdict(v), "label": v.label}

    def _version_error(e: VersionError) -> JSONResponse:
        error: dict[str, object] = {"code": e.code, "message": str(e)}
        if e.current is not None:
            error["current"] = e.current  # 409: the hash the file has now
        return JSONResponse({"error": error}, status_code=e.status)

    @app.put("/api/file")
    async def save(request: Request, path: str,
                   base: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")],
                   note: Annotated[str, StringConstraints(max_length=500)] = "") -> JSONResponse:
        """R12.2: write the request body as the new content of `path` (a document, data file or whole package of
        this project). `base`: the SHA-256 the page loaded; if the file changed on disk since, 409 and nothing is
        written. The first save keeps the original; every save is a new version (host/versions.py)."""
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > MAX_SAVE_BYTES:
            return _version_error(VersionError("MDQ_READER_TOO_BIG", "the file is too big to save", status=413))
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_SAVE_BYTES:
                return _version_error(VersionError("MDQ_READER_TOO_BIG", "the file is too big to save", status=413))
        where = store.locate(path)
        try:
            if where.package is not None and where.member:
                # R13.7: a member, in its package; R14: its hash is the package's
                sha, version = _save_member(path, bytes(body), base, note)
            else:
                version = versions.save(path, bytes(body), base=base, note=note)
                sha = version.sha256
        except VersionError as e:
            return _version_error(e)
        store.forget(where.package or path)  # a package read before the save is not served from memory
        return JSONResponse({"path": path, "sha256": sha, "version": _version_answer(version)})

    @app.post("/api/fingerprints")
    def file_fingerprints(req: FingerprintsRequest) -> dict[str, object]:
        """R13.4: the SHA-256 of each file now (a package member: its package's), or null if it is missing or not
        a file of this project. The page compares them with the last answer to see what changed on disk."""
        return {"fingerprints": {p: fingerprints.of(p) for p in req.paths}}

    @app.get("/api/draft")
    def get_draft(path: str) -> JSONResponse:
        """R13.3: the unsaved text kept for `path`, or `draft: null`."""
        try:
            d = drafts.get(path)
        except VersionError as e:
            return _version_error(e)
        return JSONResponse({"path": path, "draft": None if d is None else
                             {"base": d.base, "at": d.at, "text": d.text}})

    @app.put("/api/draft")
    async def put_draft(request: Request, path: str,
                        base: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]) -> JSONResponse:
        """R13.3: keep the request body (UTF-8 text) as the unsaved text of `path`, edited from the file `base`."""
        limit = MAX_DRAFT_CHARS * 4
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            return _version_error(VersionError("MDQ_READER_TOO_BIG", "the draft is too long to keep", status=413))
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > limit:
                return _version_error(VersionError("MDQ_READER_TOO_BIG", "the draft is too long to keep", status=413))
        try:
            text = bytes(body).decode("utf-8")
        except UnicodeDecodeError:
            return _version_error(VersionError("MDQ_READER_BAD_REQUEST", "a draft is UTF-8 text", status=400))
        try:
            d = drafts.put(path, text, base)
        except VersionError as e:
            return _version_error(e)
        return JSONResponse({"path": path, "at": d.at})

    @app.delete("/api/draft")
    def delete_draft(path: str) -> JSONResponse:
        """R13.3: forget the unsaved text of `path` (after a save, or when the user discards it)."""
        try:
            deleted = drafts.delete(path)
        except VersionError as e:
            return _version_error(e)
        return JSONResponse({"path": path, "deleted": deleted})

    def _versioned_file(path: str) -> str:
        """The file a document is saved in (R12.1): the document itself, or the whole package it is in."""
        where = store.locate(path)
        return where.package if where.package is not None else path

    # R14.5: passphrases of encrypted (sealed) histories, by the package's real path. In memory only, like R6.4.
    history_keys: dict[str, str] = {}
    keys_lock = threading.Lock()  # FastAPI runs requests on several threads

    def _history_key(package: str, value: str | None = None, *, forget: bool = False) -> str | None:
        real = str((root / package).resolve())
        with keys_lock:
            if forget:
                return history_keys.pop(real, None)
            if value is not None:
                history_keys[real] = value
            return history_keys.get(real)

    def _histories(package: str, opened: Package) -> dict[str, bytes] | None:
        """R14.5: the history members of a package whose history is sealed ({history member name: bytes}, decrypted
        with the passphrase the user gave), or None if it is not sealed (its history members are in the archive).
        VersionError 423 if it is sealed and not unlocked."""
        raw = opened.read(package_history.SEALED)
        if raw is None:
            return None
        key = _history_key(package)
        if key is None:
            raise VersionError("MDQ_READER_HISTORY_LOCKED", "the history of this package is encrypted: unlock it in "
                               "the Versions tab first (the document itself is not locked)", status=423)
        try:
            opened_histories = package_history.open_sealed(raw, key)
        except KeyRejected:
            _history_key(package, forget=True)
            raise VersionError("MDQ_READER_HISTORY_LOCKED", "the history passphrase no longer opens the history: "
                               "unlock it again", status=423) from None
        return {package_history.history_member(m): raw for m, raw in opened_histories.items()}

    def _member_of(path: str) -> tuple[str, str] | None:
        """R14: (package, member) if `path` is a member of a package (its history is inside the package). The
        package's own path still means the whole package (its versions in the project folder, R12)."""
        where = store.locate(path)
        if where.package is None or not where.member or where.member.startswith(READER_DIR):
            return None
        return where.package, where.member

    def _member_history(package: str, member: str) -> tuple[Package, list[package_history.Entry]]:
        """The opened package and the history of `member` inside it (VersionError if it cannot be read)."""
        opened = store.open(package)
        if isinstance(opened, Diagnostic):
            raise VersionError("MDQ_READER_BAD_PACKAGE", opened.message, status=409)
        sealed = _histories(package, opened)  # R14.5
        return opened, package_history.load(opened.read if sealed is None else sealed, member)

    def _project_label(v: Version) -> str:
        return f"Package {v.label.lower()} (project folder)"

    def _member_version(package: str, member: str, vid: str) -> tuple[bytes, dict[str, object]]:
        """R14.2: the bytes of version `vid` of a package member and its answer (id, label, ...): "current", one of
        its versions inside the package, or "project:<id>", the member in a whole-package version kept in the
        project folder."""
        opened, entries = _member_history(package, member)
        if vid == "current":
            data = opened.read(member)
            if data is None:
                raise VersionError("MDQ_READER_NOT_FOUND", f"no member {member} in the package", status=404)
            return data, {"id": "current", "label": "Current"}
        if vid.startswith("project:"):
            whole = versions.read(package, vid[len("project:"):])
            v = next(v for v in versions.history(package).versions if v.id == vid[len("project:"):])
            cred = store.credential(package)
            old = open_package(package, whole, passphrase=cred.passphrase if cred else None,
                               identities=cred.identities if cred else ())
            data = old.read(member) if isinstance(old, Package) else None
            if data is None:
                raise VersionError("MDQ_READER_NO_VERSION", f"{member} is not in that version of the package",
                                   status=404)
            return data, {**_version_answer(v), "id": vid, "label": _project_label(v)}
        data = package_history.read(entries, vid, member)
        return data, _version_answer(next(e.version for e in entries if e.version.id == vid))

    @app.get("/api/versions")
    def list_versions(path: str) -> JSONResponse:
        """R12.3: the versions of the file `path` (a document, or anything in a package) is saved in. Newest first,
        the Original last. `current`: the file as it is now (its hash is what a restore saves against)."""
        inside = _member_of(path)
        if inside is not None:
            return _list_member_versions(path, *inside)
        file = _versioned_file(path)
        try:
            h = versions.history(file)
        except VersionError as e:
            return _version_error(e)
        return JSONResponse({
            "path": path, "file": file, "package": store.locate(file).package == file,
            "current": None if h.current is None else {"sha256": h.current, "size": h.size},
            "changed_outside": h.changed_outside, "problem": h.problem,
            "versions": [_version_answer(v) for v in reversed(h.versions)],
        })

    def _list_member_versions(path: str, package: str, member: str) -> JSONResponse:
        """R14.2: the versions of a package member, from the package's own history (newest first, the Original last),
        then the whole-package versions the project folder kept before (`folder`). `current.sha256` is the
        PACKAGE's hash, which a restore saves against."""
        try:
            sha = versions.fingerprint(package)
            opened = store.open(package)
            folder = versions.history(package)
            encrypted = opened.encrypted if isinstance(opened, Package) else is_encrypted(versions.current(package))
            data, problem, entries, sealed, locked = None, None, [], False, False
            if isinstance(opened, Diagnostic) or sha is None:
                # locked (no key yet) or broken: no history to show, and nothing to restore against
                problem = opened.message if isinstance(opened, Diagnostic) else "the package cannot be read"
            else:
                data = opened.read(member)
                sealed = opened.read(package_history.SEALED) is not None
                try:
                    histories = _histories(package, opened)
                    entries = package_history.load(opened.read if histories is None else histories, member)
                except VersionError as e:
                    problem = str(e)
                    locked = e.code == "MDQ_READER_HISTORY_LOCKED"
        except VersionError as e:
            return _version_error(e)
        last = entries[-1].version.sha256 if entries else None
        return JSONResponse({
            "path": path, "file": member, "package": True, "package_file": package, "history": "package",
            "encrypted": encrypted,
            # R14.5: the history is encrypted with its own passphrase; `history_locked`: not unlocked yet
            "sealed": sealed, "history_locked": locked,
            "current": None if data is None else {"sha256": sha, "size": len(data)},
            "changed_outside": data is not None and last is not None and last != sha256(data),
            "problem": problem or folder.problem,
            "versions": [_version_answer(e.version) for e in reversed(entries)],
            "folder": [{**_version_answer(v), "id": f"project:{v.id}", "label": _project_label(v)}
                       for v in reversed(folder.versions)],
        })

    @app.post("/api/versions/restore")
    def restore(req: RestoreRequest) -> JSONResponse:
        """R12.5: save version `version` (the Original included) as a new version of the file `path` is saved in.
        Like any save: 409 if the file changed on disk since the page listed it; the Original is never touched."""
        inside = _member_of(req.path)
        if inside is not None:
            # R14.2: the member's text from that version, saved like any edit (recorded in the package's history)
            try:
                data, answer = _member_version(*inside, req.version)
                label = str(answer["label"])
                note = "restored from the original" if label == "Original" else f"restored from {label[0].lower()}{label[1:]}"
                sha, version = _save_member(f"{inside[0]}/{inside[1]}", data, req.base, note)
            except VersionError as e:
                return _version_error(e)
            store.forget(inside[0])
            return JSONResponse({"path": req.path, "file": inside[1], "sha256": sha, "version": _version_answer(version)})
        if req.version.startswith("project:"):
            return _version_error(VersionError("MDQ_READER_NO_VERSION", "not a version of this file", status=404))
        file = _versioned_file(req.path)
        try:
            version = versions.restore(file, req.version, base=req.base)
        except VersionError as e:
            return _version_error(e)
        store.forget(file)
        return JSONResponse({"path": req.path, "file": file, "sha256": version.sha256,
                             "version": _version_answer(version)})

    def _package_and_archive(path: str, base: str | None) -> tuple[str, bytes, Package]:
        """A plain package's path, its bytes and the package opened from them (VersionError otherwise)."""
        package = store.locate(path).package
        if package is None:
            raise VersionError("MDQ_READER_NOT_FOUND", f"not a package: {path}", status=404)
        data = versions.current(package)
        if is_encrypted(data):
            raise VersionError("MDQ_READER_NOT_SAVED", "this package is encrypted as a whole: its history is "
                               "encrypted with it", status=400)
        if base is not None and sha256(data) != base:
            raise VersionError("MDQ_READER_CHANGED_ON_DISK", f"{package} has changed on disk since it was opened: "
                               "nothing was written", status=409, current=sha256(data))
        opened = open_package(package, data)
        if isinstance(opened, Diagnostic):
            raise VersionError("MDQ_READER_BAD_PACKAGE", opened.message, status=409)
        return package, data, opened

    @app.post("/api/packages/history/encrypt")
    def encrypt_history(req: HistoryKeyRequest) -> JSONResponse:
        """R14.5: move the history of a plain package into one encrypted member, `.mdq-reader/history.age`, with its
        own passphrase (kept in memory for this session). The document stays readable by anyone."""
        if req.base is None:
            return _version_error(VersionError("MDQ_READER_BAD_REQUEST", "base is needed", status=422))
        try:
            package, data, opened = _package_and_archive(req.path, req.base)
            if opened.read(package_history.SEALED) is not None:
                raise VersionError("MDQ_READER_NOT_SAVED", "the history is already encrypted", status=409)
            names = [n for n in opened.files if n.startswith(package_history.HISTORY_DIR) and n.endswith(".json")]
            histories = {n[len(package_history.HISTORY_DIR):-len(".json")]: opened.read(n) or b"" for n in names}
            changes: dict[str, bytes | None] = dict.fromkeys(names)
            changes[package_history.SEALED] = package_history.seal(histories, req.passphrase)
            new = rewrite(data, changes)
            if isinstance(open_package(package, new), Diagnostic):
                raise VersionError("MDQ_READER_BAD_PACKAGE", "mdq would not open the package", status=400)
            sha = versions.write(package, new, base=req.base)
        except VersionError as e:
            return _version_error(e)
        except PackageWriteError as e:
            return _version_error(VersionError(e.code, str(e), status=400))
        _history_key(package, req.passphrase)
        store.forget(package)
        audit.append(clock(), "encrypt-history", document=_document_key(package))
        return JSONResponse({"path": package, "sha256": sha, "members": len(names)})

    @app.post("/api/packages/history/unlock")
    def unlock_history(req: HistoryKeyRequest) -> JSONResponse:
        """R14.5: give the passphrase of a package's encrypted history; kept in memory only if it opens it."""
        try:
            package, _, opened = _package_and_archive(req.path, None)
            raw = opened.read(package_history.SEALED)
            if raw is None:
                raise VersionError("MDQ_READER_NOT_FOUND", "the history of this package is not encrypted", status=404)
            package_history.open_sealed(raw, req.passphrase)
        except VersionError as e:
            return _version_error(e)
        except KeyRejected:
            return _version_error(VersionError("MDQ_READER_BAD_KEY", "the passphrase does not open the history",
                                               status=403))
        _history_key(package, req.passphrase)
        return JSONResponse({"path": package, "unlocked": True})

    @app.post("/api/packages/members")
    def new_member(req: NewMemberRequest) -> JSONResponse:
        """R6.9 (Victor, 2026-12-17): add a new file to a package. A name without a known ending gets `.md`. A document
        starts with its title (like New Document), a text file empty. The package is written again with the new
        member at the end, then mdq must open it and read the member back as written; otherwise nothing is written.
        An encrypted package must be unlocked and stays encrypted to the same key. Answers {path, package} (the
        new member's root-relative path and the package's new Package view); 409 if the name is taken."""
        package = store.locate(req.path).package if _inside(root, req.path) else None
        name = req.name.strip()
        lower = name.lower()
        if not lower.endswith(MEMBER_SUFFIXES):
            name += ".md"
        content = skeleton(name.rsplit("/", 1)[-1]) if name.lower().endswith((".md", ".mdq")) else b""
        if package is None and _plain_page(req.path):
            return _page_to_package(req.path, name, content)
        if package is None:
            return _version_error(VersionError("MDQ_READER_NOT_FOUND", f"not a package: {req.path}", status=404))
        try:
            data, archive, seal = _package_zip(package)
            new = seal(add_member(archive, name, content))
        except VersionError as e:
            return _version_error(e)
        except PackageWriteError as e:
            status = 409 if e.code == "MDQ_READER_NAME_TAKEN" else 400
            return _version_error(VersionError(e.code, str(e), status=status))
        cred = store.credential(package) if new is not archive else None
        checked = open_package(package, new, passphrase=cred.passphrase if cred else None,
                               identities=cred.identities if cred else ())
        if isinstance(checked, Diagnostic):
            return _version_error(VersionError("MDQ_READER_BAD_PACKAGE",
                                               f"mdq would not open the package with {name}: {checked.message}",
                                               status=400))
        if checked.read(name) != content:
            return _version_error(VersionError("MDQ_READER_BAD_PACKAGE", f"{name} did not read back as written",
                                               status=400))
        try:
            versions.write(package, new, base=sha256(data))
        except VersionError as e:
            return _version_error(e)
        view = package_view(store, f"{package}/{name}")
        return JSONResponse({"path": f"{package}/{name}", "package": None if view is None else asdict(view)},
                            status_code=201)

    def _plain_page(path: str) -> bool:
        """R6.10: `path` is a plain text `.mdq` page of the project (what New Document makes), not a package."""
        clean = _clean_relative(path)
        return (clean is not None and clean.lower().endswith(".mdq") and clean.split("/")[0] != ".mdq-reader"
                and _inside(root, clean) and (root / clean).is_file() and store.locate(clean).package is None
                and not is_package_file(root / clean))

    def _page_to_package(path: str, name: str, content: bytes) -> JSONResponse:
        """R6.10 (Victor, 2026-12-18: "you may simply add them and the app should create the minimum files"): adding
        a file to a plain `.mdq` page makes it a package with the same name: `manifest.yaml`, the page as
        `document.md` (its bytes unchanged) and the new file. mdq must open the package, read the new file back and
        compile the page with no problem it did not have before (a page that reads files beside it, an image or a
        bibliography, would lose them inside the package: refused, nothing written). Saved as a new version of the
        file (R12): the page as it was stays in Versions."""
        path = _clean_relative(path) or path
        try:
            page = versions.current(path)
        except VersionError as e:
            return _version_error(e)
        if is_encrypted(page) or page.startswith(b"PK\x03\x04"):
            return _version_error(VersionError("MDQ_READER_NOT_SAVED", f"{path} is not a plain page", status=400))
        try:
            new = add_member(package_from_page(page), name, content)
        except PackageWriteError as e:
            status = 409 if e.code == "MDQ_READER_NAME_TAKEN" else 400
            return _version_error(VersionError(e.code, str(e), status=status))
        checked = open_package(path, new)
        if isinstance(checked, Diagnostic):
            return _version_error(VersionError("MDQ_READER_BAD_PACKAGE",
                                               f"mdq would not open {path} as a package: {checked.message}", status=400))
        if checked.read(name) != content:
            return _version_error(VersionError("MDQ_READER_BAD_PACKAGE", f"{name} did not read back as written",
                                               status=400))

        def problems(outcome) -> set[tuple[str, str]]:
            return {(d.code, d.message) for d in outcome.diagnostics if d.severity == "error"}

        before = problems(compile_file(root, path))
        after = problems(compile_file(root, f"{path}/{ENTRYPOINT}", package=checked))
        lost = sorted(after - before)
        if lost:
            return _version_error(VersionError(
                "MDQ_READER_NOT_SAVED", f"{path} cannot become a package: inside it, the page would fail with "
                f"\"{lost[0][1]}\" (it reads a file beside it, which the package would not hold). Nothing was written.",
                status=400))
        try:
            versions.save(path, new, base=sha256(page), note=f"Made a package (added {name})")
        except VersionError as e:
            return _version_error(e)
        view = package_view(store, f"{path}/{name}")
        return JSONResponse({"path": f"{path}/{name}", "package": None if view is None else asdict(view),
                             "converted": True}, status_code=201)

    @app.post("/api/packages/share")
    async def share_package(req: ShareRequest) -> JSONResponse:
        """R14.3: write a copy of the package without the reader's data (its history), beside it, as
        "<name> (shared).mdq" (a number is added if that is taken: nothing is overwritten). An encrypted package
        stays encrypted, to the same key. mdq must open the copy. Answers {path, renamed}."""
        package = store.locate(req.path).package
        if package is None:
            return _version_error(VersionError("MDQ_READER_NOT_FOUND", f"not a package: {req.path}", status=404))
        try:
            data, archive, seal = _package_zip(package)
            clean = seal(strip_reader_data(archive))
        except VersionError as e:
            return _version_error(e)
        except PackageWriteError as e:
            return _version_error(VersionError(e.code, str(e), status=400))
        cred = store.credential(package) if is_encrypted(data) else None
        checked = open_package(package, clean, passphrase=cred.passphrase if cred else None,
                               identities=cred.identities if cred else ())
        if isinstance(checked, Diagnostic):
            return _version_error(VersionError("MDQ_READER_BAD_PACKAGE",
                                               f"mdq would not open the copy: {checked.message}", status=400))
        folder, _, name = package.rpartition("/")
        lower = name.lower()
        suffix = next(x for x in (".mdq.age", ".mdq") if lower.endswith(x))
        shared = f"{name[: len(name) - len(suffix)]} (shared){suffix}"

        async def body():
            yield clean

        try:
            copied = await save_file(root, folder, shared, body(), max_bytes=MAX_SAVE_BYTES)
        except CopyError as e:
            return JSONResponse({"error": {"code": e.code, "message": str(e)}}, status_code=e.status)
        return JSONResponse({"path": copied.path, "renamed": copied.renamed})

    @app.post("/api/versions/compare")
    def compare(req: CompareRequest) -> JSONResponse:
        """R12.4: what changed from version `a` to version `b`. Reads only; writes nothing."""
        inside = _member_of(req.path)
        if inside is not None:
            # R14.2: a package member's versions, as one text each
            try:
                (old_m, a), (new_m, b) = (_member_version(*inside, vid) for vid in (req.a, req.b))
            except VersionError as e:
                return _version_error(e)
            member = inside[1]
            diffs, truncated = diff_files({member: old_m}, {member: new_m},
                                          lambda name: name.lower().endswith(TEXT_SUFFIXES))
            return JSONResponse({
                "path": req.path, "file": member, "a": {"id": a["id"], "label": a["label"]},
                "b": {"id": b["id"], "label": b["label"]}, "identical": not diffs, "truncated": truncated,
                "files": [asdict(d) for d in diffs]})
        if "project:" in req.a + req.b:
            return _version_error(VersionError("MDQ_READER_NO_VERSION", "not a version of this file", status=404))
        file = _versioned_file(req.path)
        try:
            history = versions.history(file)
            labels = {v.id: v.label for v in history.versions} | {"current": "Current"}
            for vid in (req.a, req.b):
                if vid not in labels:
                    raise VersionError("MDQ_READER_NO_VERSION", f"{file} has no version {vid!r}", status=404)
            old, new = (versions.current(file) if vid == "current" else versions.read(file, vid)
                        for vid in (req.a, req.b))
        except VersionError as e:
            return _version_error(e)
        if store.locate(file).package != file:  # a document or data file: one text
            files_a, files_b = {file: old}, {file: new}
        else:
            # A package is compared member by member, each opened as mdq opens it (a key the user gave is used).
            cred = store.credential(file)
            opened = [open_package(file, data, passphrase=cred.passphrase if cred else None,
                                   identities=cred.identities if cred else ()) for data in (old, new)]
            for o in opened:
                if isinstance(o, Diagnostic):
                    return JSONResponse({"error": {"code": o.code, "message": o.message}}, status_code=409)
            files_a, files_b = ({m: o.read(m) or b"" for m in o.files  # type: ignore[union-attr]
                                 if not m.startswith(READER_DIR)} for o in opened)
        diffs, truncated = diff_files(files_a, files_b, lambda name: name.lower().endswith(TEXT_SUFFIXES))
        return JSONResponse({
            "path": req.path, "file": file,
            "a": {"id": req.a, "label": labels[req.a]}, "b": {"id": req.b, "label": labels[req.b]},
            "identical": not diffs, "truncated": truncated, "files": [asdict(d) for d in diffs],
        })

    @app.get("/api/projects")
    def projects() -> dict[str, object]:
        """R9.3: the user's project folders (the shell's recent list), the shown one first. `can_switch`: the page
        runs in the desktop app, which opens a project when the page asks (`/_desktop/open-project`)."""
        return {"projects": [asdict(p) for p in list_projects(user.folder, root)], "can_switch": desktop}

    @app.get("/_desktop/{request:path}", include_in_schema=False)
    def desktop_request(request: str) -> Response:
        """R9.3: requests to the desktop app are taken by the app before they reach the server. If one arrives
        anyway (a browser, not the app), answer "no content": the browser then stays on the page."""
        return Response(status_code=204)

    @app.get("/api/tree")
    def tree(all: bool = False) -> dict[str, object]:
        # R9.2: `?all=true` lists every file and folder (the Explorer); without it, documents only (R2.1).
        listing = list_files(root) if all else list_documents(root)
        return {
            "root": root.name,
            "entries": [asdict(e) for e in listing.entries],
            "truncated": listing.truncated,
        }

    @app.post("/api/files")
    async def copy_file(request: Request, name: str, folder: str = "") -> JSONResponse:
        """R9.5: save the request body as file `name` in root-relative `folder`; answers {path, renamed}."""
        length = request.headers.get("content-length", "")
        try:
            if length.isdigit() and int(length) > MAX_COPY_BYTES:
                raise CopyError("MDQ_READER_TOO_BIG", f"{name} is bigger than {MAX_COPY_BYTES // (1024 * 1024)} MiB",
                                status=413)
            copied = await save_file(root, folder, name, request.stream())
        except CopyError as e:
            return JSONResponse({"error": {"code": e.code, "message": str(e)}}, status_code=e.status)
        return JSONResponse(asdict(copied), status_code=201)

    @app.post("/api/folders")
    def copy_folder(name: str, folder: str = "", exact: bool = False) -> JSONResponse:
        """R9.5: create folder `name` in `folder` (a dropped folder; its files follow one by one). R20.4 `exact`:
        New folder from the + menu, where a taken name is refused (409) instead of numbered."""
        try:
            copied = make_folder(root, folder, name, exact=exact)
        except CopyError as e:
            return JSONResponse({"error": {"code": e.code, "message": str(e)}}, status_code=e.status)
        return JSONResponse(asdict(copied), status_code=201)

    def _managed(moved: Moved, status: int = 200) -> JSONResponse:
        return JSONResponse(asdict(moved), status_code=status)

    def _manage_error(e: CopyError) -> JSONResponse:
        return JSONResponse({"error": {"code": e.code, "message": str(e)}}, status_code=e.status)

    @app.post("/api/files/rename")
    def rename_entry(req: ManageRequest) -> JSONResponse:
        """R20.5: rename a file or folder in place; its versions, draft and recorded values follow it. A taken name
        is refused (409); nothing is overwritten."""
        if req.name is None:
            return _manage_error(CopyError("MDQ_READER_BAD_NAME", "a name is needed"))
        try:
            return _managed(rename(root, req.path, req.name, guard=versions.lock))
        except CopyError as e:
            return _manage_error(e)

    @app.post("/api/files/move-check")
    def move_check(req: ManageRequest) -> JSONResponse:
        """R20.6: before a move, the links that cross the edge of `path` (they would break): from documents outside
        it into it, and from documents inside it to the rest. Reads only; compiles each document once. R20.8: a
        path the Explorer may not change is refused here too, as the move itself would be."""
        try:
            source_entry(root, req.path)
        except CopyError as e:
            return _manage_error(e)
        found, complete = links_across(root, req.path, store, folder=req.folder)
        return JSONResponse({"links": [asdict(x) for x in found], "complete": complete})

    @app.post("/api/files/move")
    def move_entry(req: ManageRequest) -> JSONResponse:
        """R20.6: move a file or folder into `folder` ("" = the top), keeping its name; its versions and draft
        follow. A taken name there is refused (409); nothing is overwritten. The page asks /api/files/move-check
        first and warns about links that would break."""
        try:
            return _managed(move(root, req.path, req.folder or "", guard=versions.lock))
        except CopyError as e:
            return _manage_error(e)

    @app.post("/api/files/trash")
    def trash_entry(req: ManageRequest) -> JSONResponse:
        """R20.7: move a file or folder to the system Trash (never deleted for good); its versions stay in
        `.mdq-reader`, so putting it back from the Trash keeps its history."""
        try:
            return _managed(trash(root, req.path, guard=versions.lock))
        except CopyError as e:
            return _manage_error(e)

    @app.post("/api/files/duplicate")
    def duplicate_entry(req: ManageRequest) -> JSONResponse:
        """R20.5: copy a file or folder beside itself as "name copy" (numbered if taken); no versions are copied."""
        try:
            return _managed(duplicate(root, req.path), status=201)
        except CopyError as e:
            return _manage_error(e)

    @app.post("/api/documents")
    def create_document(name: Annotated[str, StringConstraints(min_length=1, max_length=255)],
                        folder: str = "", kind: str = "page") -> JSONResponse:
        """R13.6: a new document `name` in `folder`, with a title to start from; 409 if the name is taken.
        R20.4 `kind=package`: a new .mdq package instead (manifest.yaml + document.md holding the same first text),
        checked by mdq before it is written."""
        if kind not in ("page", "package"):
            return JSONResponse({"error": {"code": "MDQ_READER_BAD_KIND", "message": f"unknown kind: {kind}"}},
                                status_code=400)
        try:
            content = None
            if kind == "package":
                file_name = document_name(name, package=True)
                content = package_from_page(skeleton(file_name))
                checked = open_package(file_name, content)
                if isinstance(checked, Diagnostic):  # never expected: the reader's own minimal package
                    raise CopyError("MDQ_READER_BAD_PACKAGE", f"mdq would not open the new package: {checked.message}")
            made = new_document(root, folder, name, content=content, package=kind == "package")
        except CopyError as e:
            return JSONResponse({"error": {"code": e.code, "message": str(e)}}, status_code=e.status)
        return JSONResponse({"path": made.path}, status_code=201)

    @app.get("/api/recent-documents")
    def recent() -> dict[str, object]:
        """R13.6, the Files pane: the project's documents changed most recently."""
        docs = [e.path for e in list_documents(root).entries if e.kind == "doc"]
        return {"documents": recent_documents(root, docs)}

    def _document_key(path: str) -> str:
        """The identity an approval is stored under: the document's real absolute path. Approving one copy of a
        project does not approve another copy elsewhere."""
        return str((root / path).resolve())

    def _shown_document(key: str) -> str:
        p = Path(key)
        return p.relative_to(root).as_posix() if p.is_relative_to(root) else key

    def _package(path: str):
        package, _ = store.resolve(path)
        return package

    def _exists(path: str) -> bool:
        """A document the permission and refresh routes may act on: under the root, in the folder or a package."""
        return _inside(root, path) and store.is_file(path)

    def _permission(path: str, sources: tuple, text: str | None = None) -> dict[str, object] | None:
        """R5.3: what the document asks for, what the user approved, and whether Refresh may fetch. `text`: the
        document's unsaved text (R18.4)."""
        if not sources:
            return None
        settings, _ = user.load()
        grant = user.grant_for(_document_key(path))
        allowed = settings.trusted_hosts + (grant.hosts if grant else ())
        view = document_policy(root, path, settings.layer(allowed), READER_POLICY, _package(path), text)
        if isinstance(view, Diagnostic):
            return {"state": "invalid", "message": view.message, "hosts": [], "missing": [], "trusted": [],
                    "network": settings.network, "grant": None, "requested": None, "effective": None}
        off = tuple(r.file for r in view.requests if r.network == "none" or r.security_network == "none")
        p = decide(sources, view.requested_network, view.requested_hosts, off, settings, grant)
        return {
            "state": p.state, "message": p.message, "hosts": list(p.hosts), "missing": list(p.missing),
            "trusted": list(p.trusted), "network": settings.network,
            "grant": None if grant is None else {"hosts": list(grant.hosts), "granted_at": grant.granted_at},
            "requested": {"network": view.requested_network,
                          "hosts": None if view.requested_hosts is None else list(view.requested_hosts),
                          "files": [asdict(r) for r in view.requests]},
            "effective": view.effective,
        }

    def _settings_answer(problem: str | None = None) -> dict[str, object]:
        settings, broken = user.load()
        effective, _ = check_policy_layer(settings.layer(settings.trusted_hosts), READER_POLICY)
        diagnostics = [asdict(d) for d in (broken,) if d is not None]
        if problem is not None:
            diagnostics.append(asdict(Diagnostic("MDQ_READER_BAD_SETTINGS", problem, severity="error",
                                                 hint="Nothing was saved.")))
        return {
            "network": settings.network, "trusted_hosts": list(settings.trusted_hosts),
            "timeout": settings.timeout, "max_bytes": settings.max_bytes,
            # what mdq really applies (it clamps limits to its hard caps)
            "limits": None if effective is None else {k: effective[k] for k in ("timeout", "max_bytes")},
            "stored": user.folder is not None, "saved": problem is None, "diagnostics": diagnostics,
            "grants": [{"document": _shown_document(g.document), "key": g.document, "hosts": list(g.hosts),
                        "granted_at": g.granted_at} for g in sorted(user.grants().values(), key=lambda g: g.document)],
        }

    @app.get("/api/appearance")
    def get_appearance() -> dict[str, object]:
        """R10.2: the theme choice: "system" (follow the computer), "light" or "dark"."""
        # `desktop`: the page tells the app when the choice changes (`/_desktop/appearance`, R10.4)
        return {"theme": appearance.load(), "stored": user.folder is not None, "desktop": desktop}

    @app.put("/api/appearance")
    def put_appearance(req: AppearanceRequest) -> dict[str, object]:
        appearance.save(req.theme)
        return get_appearance()

    @app.get("/api/settings")
    def get_settings() -> dict[str, object]:
        answer = _settings_answer()
        answer["saved"] = False
        return answer

    @app.put("/api/settings")
    def put_settings(req: SettingsRequest) -> dict[str, object]:
        hosts = tuple(dict.fromkeys(h.strip().lower() for h in req.trusted_hosts if h.strip()))
        settings = Settings(req.network, hosts, req.timeout, req.max_bytes)
        # mdq judges host patterns and limits; a value it refuses is reported and nothing is saved.
        _, problem = check_policy_layer(settings.layer(settings.trusted_hosts), READER_POLICY)
        if problem is None:
            user.save(settings)
            audit.append(clock(), "settings", network=settings.network, trusted_hosts=list(settings.trusted_hosts),
                         timeout=settings.timeout, max_bytes=settings.max_bytes)
        return _settings_answer(problem)

    @app.post("/api/permission")
    def permission(req: PermissionRequest) -> dict[str, object]:
        """Approve (or withdraw) the network request of one document. The hosts approved are the ones its sources
        use, computed here from its declarations: the page never chooses them."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        req.path = store.canonical(req.path)
        sources = declared_sources(root, req.path, _package(req.path))
        key = _document_key(req.path)
        if not req.allow:
            if user.revoke(key):
                audit.append(clock(), "withdraw", document=key)
            return {"path": req.path, "changed": True, "permission": _permission(req.path, sources)}
        current = _permission(req.path, sources)
        if current is None or current["state"] not in ("needs_approval", "approved"):
            # nothing to approve, or approving would change nothing (network off, document off, ...)
            return {"path": req.path, "changed": False, "permission": current}
        grant = user.approve(key, tuple(current["hosts"]), clock())  # type: ignore[arg-type]
        audit.append(grant.granted_at, "approve", document=key, hosts=list(grant.hosts))
        return {"path": req.path, "changed": True, "permission": _permission(req.path, sources)}

    @app.post("/api/refresh")
    def refresh(req: RefreshRequest) -> dict[str, object]:
        """Fetch every sourced value of an approved document through mdq's resolver and record them in its
        snapshot (R5.4). All or nothing: if one value fails, the snapshot is left as it was (no stale value is
        mixed with fresh ones, and none replaces a failed one)."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        req.path = store.canonical(req.path)
        sources = declared_sources(root, req.path, _package(req.path))
        permission = _permission(req.path, sources)
        answer: dict[str, object] = {"path": req.path, "refreshed": False, "snapshot": None, "fetched": [],
                                     "diagnostics": [], "permission": permission}
        if permission is None:
            return answer  # nothing to fetch
        key = _document_key(req.path)
        if permission["state"] != "approved":
            answer["diagnostics"] = [asdict(Diagnostic("MDQ_READER_NOT_APPROVED", str(permission["message"]),
                                                       path=req.path, hint="Nothing was fetched."))]
            audit.append(clock(), "refused", document=key, state=permission["state"])
            return answer
        settings, _ = user.load()
        grant = user.grant_for(_document_key(req.path))
        layer = settings.layer(settings.trusted_hosts + (grant.hosts if grant else ()))
        entries, fetched, problems, logged = [], [], [], []
        for s in sources:
            at = clock()
            got = fetch_source(root, req.path, s.name, transport=transport, retrieved_at=at, host_layer=layer,
                               reader_layer=READER_POLICY, headers={"User-Agent": USER_AGENT},
                               package=_package(req.path))
            if isinstance(got, Diagnostic):
                problems.append(got)
                fetched.append({"name": s.name, "host": s.host, "ok": False, "code": got.code})
                logged.append({"name": s.name, "host": s.host, "ok": False, "code": got.code, "at": at})
            else:
                entries.append(got)
                fetched.append({"name": s.name, "host": s.host, "ok": True, "code": None})
                src = got["source"]
                logged.append({"name": s.name, "host": s.host, "ok": True, "origin": src["origin"],  # type: ignore[index]
                               "key": src["key"], "retrieved_at": got["retrieved_at"]})  # type: ignore[index]
        answer["fetched"] = fetched
        if problems:
            answer["diagnostics"] = [asdict(d) for d in problems]
        else:
            try:
                answer["snapshot"] = save_snapshot(root, req.path, entries, clock())
                answer["refreshed"] = True
            except (SnapshotError, OSError) as e:
                answer["diagnostics"] = [asdict(Diagnostic(
                    "MDQ_READER_SNAPSHOT_NOT_WRITTEN", str(e), path=req.path,
                    hint="The values were fetched but not recorded."))]
        audit.append(clock(), "refresh", document=key, policy=permission["effective"], values=logged,
                     recorded=answer["refreshed"], snapshot=answer["snapshot"])
        return answer

    # --- R18 Properties and sources ------------------------------------------------------------------------------

    def _metadata_answer(path: str, text: str, kind: str, unsaved: bool) -> dict[str, object]:
        """The metadata of `text` (the document `path`) and its sourced variables, as the panel shows them."""
        meta, problem = read_metadata(text, kind)
        package = _package(path)
        forms, sources_problem = (), None
        if kind == "markdown":
            forms, sources_problem = source_forms(root, path, package, text if unsaved else None)
        own = meta.get("variables") if isinstance(meta, dict) else None
        own = own if isinstance(own, dict) else {}
        # R18.2 Raw YAML: where the front matter is (its `---` lines included), from mdq's outline
        found = next((b for b in outline(text)[0] if b.kind == "front_matter"), None) if kind == "markdown" else None
        return {
            "path": path, "kind": kind, "metadata": meta, "problem": asdict(problem) if problem else None,
            "front_matter": None if found is None else {"start_line": found.start_line, "end_line": found.end_line},
            # `here`: declared in this text (editable); otherwise in another metadata file (shown, not edited)
            "sources": [{**asdict(f), "here": f.name in own} for f in forms],
            "sources_problem": asdict(sources_problem) if sources_problem else None,
            # the unsaved text of a package member is not looked at for sources (read from the package)
            "sources_saved_only": unsaved and package is not None,
        }

    @app.post("/api/metadata")
    def metadata(req: MetadataRequest) -> dict[str, object]:
        """R18.1/R18.2: read the document's front matter, or change ONE key of it through mdq (set, remove, rename)
        and answer the new text. Nothing is written: the page puts the new text in the editor as one change, which
        is saved like any edit (Cmd+S, versions). A change mdq refuses is the problem, and the text is unchanged."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        path = store.canonical(req.path)
        kind = metadata_kind(path)
        text = req.text
        if text is None:
            if req.op != "read":
                raise HTTPException(status_code=422, detail="a change needs the editor's text")
            try:
                src = read_source(root, path, store)
            except SourceError as e:
                return {"path": path, "kind": kind, "text": None, "changed": False, "metadata": None,
                        "problem": asdict(Diagnostic(e.code, str(e), path=path)), "front_matter": None, "sources": [],
                        "sources_problem": None, "sources_saved_only": False}
            text = src.text
        new, problem = text, None
        if req.op != "read":
            if not req.key:
                raise HTTPException(status_code=422, detail="a change needs a key")
            if req.op == "rename" and req.new_name is None:
                raise HTTPException(status_code=422, detail="rename needs new_name")
            edited, problem = edit_metadata(text, req.op, req.key, req.value, req.new_name, kind)
            new = text if edited is None else edited
        answer = _metadata_answer(path, new, kind, unsaved=req.text is not None)
        if problem is not None:  # the change was refused: what is shown is the text as it was
            answer["problem"] = asdict(replace(problem, path=problem.path or path))
        return {**answer, "text": new, "changed": new != text}

    @app.post("/api/variables/uses")
    def variables_uses(req: UsesRequest) -> dict[str, object]:
        """R19.3: every use of a variable in the editor's text, listed by mdq (kind, name, offsets, line, column).
        Nothing is written. A text mdq cannot read is the problem, and no uses."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        path = store.canonical(req.path)
        if metadata_kind(path) != "markdown":
            return {"path": path, "uses": [], "problem": None}
        uses, problem = variable_uses(req.text)
        return {"path": path, "uses": [asdict(u) for u in uses], "problem": asdict(problem) if problem else None}

    @app.post("/api/variables/rename")
    def variables_rename(req: RenameRequest) -> dict[str, object]:
        """R19.3: the editor's text with one variable renamed (its declaration by mdq's front-matter editor and, with
        `everywhere`, every use mdq lists). Nothing is written: the page puts the text in the editor as one change. A
        refused rename is the problem, and the text is unchanged."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        path = store.canonical(req.path)
        if metadata_kind(path) != "markdown":
            raise HTTPException(status_code=422, detail="variables are renamed in a Markdown document")
        new, problem = rename_variable(req.text, req.name, req.new_name, req.everywhere)
        if new is None:
            return {"path": path, "text": req.text, "changed": False,
                    "problem": asdict(replace(problem, path=problem.path or path)) if problem else None}
        return {"path": path, "text": new, "changed": new != req.text, "problem": None}

    @app.post("/api/sources/use")
    def source_use(req: SourceUseRequest) -> dict[str, object]:
        """R18.3: is the sourced variable `name` used? mdq compiles the text without its declaration (offline, with
        the recorded values and inputs): an unknown-name problem means it is used. `used` is None when mdq cannot
        tell (the document does not compile for another reason, or it is in a package)."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        path = store.canonical(req.path)
        answer: dict[str, object] = {"path": path, "name": req.name, "used": None, "message": None}
        if _package(path) is not None or metadata_kind(path) != "markdown":
            return answer
        removed, problem = edit_metadata(req.text, "remove", ["variables", req.name])
        if removed is None:
            answer["message"] = problem.message if problem else None
            return answer
        # mdq stops at the first sourced value with no recorded entry, before it looks at the body. So every other
        # sourced variable becomes an input with a stand-in value of its type, in this text and in the metadata files
        # it reads (found by a first compile): only whether the body still compiles is asked, never what it shows.
        stand_ins: dict[str, str] = {}
        removed = _stand_in_sources(removed, "markdown", stand_ins)
        if removed is None:
            return answer
        replaced = {path: removed.encode("utf-8")}
        rates = load_rates(root)
        valuation, _ = choose_valuation(rates, None)
        snapshot = load_snapshot(root, path) if _inside(root, path) else None
        for _attempt in range(2):
            _, outcome = compile_document(store, path, replaced=replaced, rich=True,
                                          inputs={**stand_ins, **req.inputs}, observations=rates.observations,
                                          valuation=valuation.value, snapshot=snapshot.entries if snapshot else ())
            if outcome.markdown is not None or not any(d.message.startswith("no snapshot entry")
                                                       for d in outcome.diagnostics):
                break
            for f in outcome.files:
                if f in replaced or metadata_kind(f) != "yaml" or not _inside(root, f) or not (root / f).is_file():
                    continue
                try:
                    text = (root / f).read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                changed = _stand_in_sources(text, "yaml", stand_ins)
                if changed is not None and changed != text:
                    replaced[f] = changed.encode("utf-8")
        if outcome.markdown is not None:
            answer["used"] = False
            return answer
        for d in outcome.diagnostics:
            if d.code in ("MDQ_UNDEFINED_VARIABLE", "MDQ_CALC_ERROR") and re.search(
                    rf"(?<![\w.]){re.escape(req.name)}(?![\w])", d.message):
                answer["used"], answer["message"] = True, d.message
                return answer
        answer["message"] = outcome.diagnostics[0].message if outcome.diagnostics else None
        return answer

    @app.post("/api/sources/test")
    def source_test(req: SourceTestRequest) -> dict[str, object]:
        """R18.4: fetch ONE sourced value now, through mdq's resolver and the R5 policy, to show it. Nothing is
        recorded (no snapshot, the document is unchanged); the fetch is in the audit log. Refused, with nothing
        fetched, unless the document is approved for its hosts (or they are trusted) and the network is on."""
        if not _exists(req.path):
            raise HTTPException(status_code=404)
        path = store.canonical(req.path)
        package = _package(path)
        text = req.text if package is None else None  # a package member is tested as saved
        sources = declared_sources(root, path, package, text)
        answer: dict[str, object] = {"path": path, "name": req.name, "ok": False, "refused": False, "value": None,
                                     "type": None, "unit": None, "retrieved_at": None, "host": None,
                                     "diagnostic": None, "saved_only": package is not None and req.text is not None}
        spec = next((s for s in sources if s.name == req.name), None)
        if spec is None:
            answer["diagnostic"] = asdict(Diagnostic("MDQ_READER_NOT_DECLARED", f"{req.name} is not a sourced "
                                                     "variable of this document", path=path))
            return answer
        answer["host"] = spec.host
        key = _document_key(path)
        permission = _permission(path, sources, text)
        if permission is None or permission["state"] != "approved":
            answer["refused"] = True
            message = str(permission["message"]) if permission else "nothing to fetch"
            answer["diagnostic"] = asdict(Diagnostic(
                "MDQ_READER_NOT_APPROVED", message, path=path,
                hint="Nothing was fetched. Allow the document's hosts under Data > Sources (save first if you "
                     "added a host), with the network on in Settings."))
            audit.append(clock(), "test-refused", document=key, name=req.name, host=spec.host,
                         state=None if permission is None else permission["state"])
            return answer
        settings, _ = user.load()
        grant = user.grant_for(key)
        layer = settings.layer(settings.trusted_hosts + (grant.hosts if grant else ()))
        at = clock()
        got = fetch_source(root, path, req.name, transport=transport, retrieved_at=at, host_layer=layer,
                           reader_layer=READER_POLICY, headers={"User-Agent": USER_AGENT}, package=package,
                           text=text)
        if isinstance(got, Diagnostic):
            answer["diagnostic"] = asdict(got)
            audit.append(at, "test", document=key, name=req.name, host=spec.host, ok=False, code=got.code)
            return answer
        answer.update(ok=True, value=value_text(got["value"]), type=got.get("type", spec.type),
                      unit=got.get("unit", spec.unit), retrieved_at=got.get("retrieved_at", at))
        audit.append(at, "test", document=key, name=req.name, host=spec.host, ok=True,
                     retrieved_at=answer["retrieved_at"])
        return answer

    def _package_of(path: str) -> str:
        where = store.locate(path)
        if where.package is None:
            raise HTTPException(status_code=404)
        return where.package

    @app.post("/api/package")
    def package_info(req: SourceRequest) -> dict[str, object]:
        """R6.8: the Package view of the package `path` is (or is in): its files, for the Explorer; null when `path` is
        in no package. A locked or broken package lists no files. Nothing is written."""
        view = package_view(store, req.path) if _inside(root, req.path) else None
        return {"path": req.path, "package": None if view is None else asdict(view)}

    @app.post("/api/unlock")
    def unlock(req: UnlockRequest) -> dict[str, object]:
        """Try a key on an encrypted package. Kept in memory for this server only if mdq accepts it: never written,
        logged or sent back. The audit log records that a package was unlocked, and how, never the key."""
        package = _package_of(req.path)
        key = _document_key(package)
        answer: dict[str, object] = {"path": package, "unlocked": False, "diagnostics": []}
        try:
            if (req.passphrase is None) == (req.identity is None):
                raise BadKey("give a passphrase or an age identity")
            cred = Credential(passphrase=req.passphrase) if req.passphrase is not None \
                else Credential(identities=parse_identities(req.identity or ""))
        except BadKey as e:
            answer["diagnostics"] = [asdict(Diagnostic("MDQ_READER_BAD_KEY", str(e), path=package,
                                                       hint="Nothing was tried."))]
            return answer
        opened = store.unlock(package, cred)
        if isinstance(opened, Diagnostic):
            answer["diagnostics"] = [asdict(opened)]
            audit.append(clock(), "unlock", document=key, key=cred.kind, ok=False, code=opened.code)
            return answer
        answer["unlocked"] = opened.encrypted
        if opened.encrypted:
            audit.append(clock(), "unlock", document=key, key=cred.kind, ok=True)
        return answer

    @app.post("/api/lock")
    def lock(req: LockRequest) -> dict[str, object]:
        """Forget the key of a package and its decrypted contents."""
        package = _package_of(req.path)
        locked = store.lock(package)
        locked = _history_key(package, forget=True) is not None or locked  # R14.5: its history's key too
        if locked:
            audit.append(clock(), "lock", document=_document_key(package))
        return {"path": package, "locked": locked}

    @app.post("/api/revoke")
    def revoke(req: RevokeRequest) -> dict[str, object]:
        """Withdraw an approval listed in the Settings view (by its stored key)."""
        changed = user.revoke(req.document)
        if changed:
            audit.append(clock(), "withdraw", document=req.document)
        return {"changed": changed, "settings": _settings_answer()}

    @app.get("/api/audit")
    def audit_log(limit: Annotated[int, Field(ge=1, le=2000)] = 200) -> dict[str, object]:
        """The newest records of the user's audit log, newest first (R5.5). Documents under this root are shown
        root-relative."""
        records = [{**r, "document": _shown_document(str(r["document"]))} if "document" in r else r
                   for r in audit.records(limit)]
        return {"records": records, "stored": audit.folder is not None}

    @app.get("/doc/{path:path}", include_in_schema=False)
    def document_file(path: str) -> Response:
        media_type = IMAGE_TYPES.get(Path(path).suffix.lower())
        if media_type is not None and store.locate(path).package is not None:
            data = store.member_bytes(path)  # R6.2: an image inside a package, from memory
            if data is None:
                raise HTTPException(status_code=404)
            return Response(data, media_type=media_type, headers=_FILE_HEADERS)
        # resolve() follows symlinks and `..`, so the check below sees where the file really is.
        target = (root / path).resolve()
        if media_type is None or not _inside(root, path) or not target.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(target, media_type=media_type, headers=_FILE_HEADERS)

    return app
