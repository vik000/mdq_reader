"""Broken-link check (R2.5): which links and images of a rendered document go nowhere.

mdq already refuses broken *references* (`[[missing.md]]`, `![[x.md#No such heading]]`: MDQ_MISSING_IMPORT,
MDQ_UNRESOLVED_REFERENCE) and import cycles. It does not look at plain Markdown links and images, because
where they lead is the host's business. This module checks those, after compiling, as warnings:

- `MDQ_READER_BROKEN_LINK`: a link to a document or file that does not exist, to a heading or anchor that
  is not in its target, to a folder with no index document, or one that leaves the project root;
- `MDQ_READER_BROKEN_IMAGE`: an image file that does not exist or that leaves the root.

`check_project` follows links from the index document through every reachable document, the way a reader
would click through the project (R2.6's gate: a multi-file project has no broken links).

This sits above the host and render layers: it compiles and renders, so it is used by the API and by tests,
never by host/ or render/.
"""
from __future__ import annotations

import os
import posixpath
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from mdq_reader.host.diagnostics import Diagnostic
from mdq_reader.host.mdq_adapter import ENCRYPTED_HINT
from mdq_reader.host.packages import PackageStore, compile_document
from mdq_reader.host.project import default_entry, is_document, list_documents
from mdq_reader.host.snapshots import recorded
from mdq_reader.render.html import element_ids, references, render
from mdq_reader.render.links import Target, folder_of, resolve

__all__ = ["BROKEN_IMAGE", "BROKEN_LINK", "LOCKED", "MAX_DOCUMENTS", "Checker", "LinkAcross", "check_project",
           "links_across"]

BROKEN_LINK = "MDQ_READER_BROKEN_LINK"
BROKEN_IMAGE = "MDQ_READER_BROKEN_IMAGE"
LOCKED = "MDQ_READER_LOCKED"  # severity "info": an encrypted package the check could not open (R6.4)
MAX_DOCUMENTS = 500  # documents compiled per check; beyond that, anchors in further targets are not checked


def _warning(code: str, document: str, message: str) -> Diagnostic:
    return Diagnostic(code=code, message=message, path=document, severity="warning")


@dataclass(frozen=True)
class _Page:
    ok: bool  # compiled without problems (only then are its anchors known)
    ids: frozenset[str]
    links: tuple[tuple[str, Target], ...]  # (href as written, resolved)
    images: tuple[tuple[str, Target], ...]  # (src as written, resolved)


def _analyse(document: str, markdown: str | None) -> _Page:
    if markdown is None:
        return _Page(False, frozenset(), (), ())
    folder = folder_of(document)
    refs = references(markdown)
    return _Page(
        True,
        frozenset(element_ids(render(markdown, document=document, rich=True))),
        tuple((href, resolve(href, folder)) for tag, href in refs if tag == "a"),
        tuple((src, resolve(src, folder)) for tag, src in refs if tag == "img"),
    )


@dataclass
class Checker:
    """Checks documents under one root, compiling each link target at most once."""

    root: Path
    store: PackageStore | None = None  # R6: packages under the root (shared with the API, so they open once)
    _pages: dict[str, _Page] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.root = Path(self.root).resolve()
        if self.store is None:
            self.store = PackageStore(self.root)

    def _inside(self, rel: str) -> Path | None:
        target = (self.root / rel).resolve()
        return target if target.is_relative_to(self.root) else None

    def _remember(self, document: str, page: _Page) -> _Page:
        if len(self._pages) < MAX_DOCUMENTS:
            self._pages[document] = page
        return page

    def page(self, document: str, markdown: str | None = None) -> _Page | None:
        """`document` compiled and analysed (`markdown`: its compiled Markdown, if already known). None when
        the budget of MAX_DOCUMENTS is spent and it was not compiled before."""
        cached = self._pages.get(document)
        if cached is not None:
            return cached
        if markdown is not None:
            return self._remember(document, _analyse(document, markdown))
        if len(self._pages) >= MAX_DOCUMENTS:
            return None
        shown = self.store.canonical(document)
        _, outcome = compile_document(self.store, shown, snapshot=recorded(self.root, shown))
        # A package compiles its entrypoint: its links are relative to that member (R6.1).
        return self._remember(document, _analyse(shown, outcome.markdown))

    def document_path(self, target: Target) -> str | None:
        """The document a `document` target opens (a folder's index document), or None if there is none."""
        path = target.path or ""
        if path == "" or path.endswith("/"):
            folder = path.rstrip("/")
            real = self._inside(folder)
            return default_entry(self.root, folder) if real is not None and real.is_dir() else None
        return path if self.store.is_file(path) else None

    def check(self, document: str, markdown: str) -> tuple[Diagnostic, ...]:
        """Warnings for the links and images of `document`, whose compiled Markdown is `markdown`."""
        page = self.page(document, markdown)
        assert page is not None  # given the Markdown, a page is always made
        out: list[Diagnostic] = []
        seen: set[tuple[str, str]] = set()

        def report(code: str, written: str, why: str) -> None:
            if (code, written) not in seen:
                seen.add((code, written))
                kind = "image" if code == BROKEN_IMAGE else "link"
                out.append(_warning(code, document, f'{kind} "{written}": {why}'))

        for written, target in page.links:
            why = self._link_problem(page, target, written)
            if why:
                report(BROKEN_LINK, written, why)
        for written, target in page.images:
            why = self._image_problem(target, written)
            if why:
                report(BROKEN_IMAGE, written, why)
        return tuple(out)

    def _link_problem(self, page: _Page, target: Target, written: str) -> str | None:
        if target.kind == "invalid":
            # Web links with other schemes are dropped by the sanitiser on purpose; a path is a mistake.
            return None if _is_remote(written) else "it leads outside the project folder"
        if target.kind == "anchor":
            if target.fragment and not _has_anchor(page, target.fragment):
                return f'no heading or anchor "{unquote(target.fragment)}" in this document'
            return None
        if target.kind == "document":
            path = self.document_path(target)
            if path is None:
                folder = (target.path or "") == "" or (target.path or "").endswith("/")
                return "that folder has no index document" if folder else f"{target.path} does not exist"
            if target.fragment:
                other = self.page(path)
                # A target that does not compile on its own shows its own problems when opened.
                if other is not None and other.ok and not _has_anchor(other, target.fragment):
                    return f'no heading or anchor "{unquote(target.fragment)}" in {path}'
            return None
        if target.kind == "file":
            return None if self.store.is_file(target.path or "") else f"{target.path} does not exist"
        return None  # external

    def _image_problem(self, target: Target, written: str) -> str | None:
        if _is_remote(written):
            return "remote and data: images are never loaded (viewing a document fetches nothing)"
        if target.kind == "invalid":
            return "it is outside the project folder"
        if target.kind != "image":
            return "not an image type the reader shows (png, jpg, gif, webp, avif, svg)"
        return None if self.store.is_file(target.path or "") else f"{target.path} does not exist"


def _has_anchor(page: _Page, fragment: str) -> bool:
    return unquote(fragment) in page.ids or fragment in page.ids


def _is_remote(src: str) -> bool:
    v = src.strip().lower()
    return v.startswith("//") or ":" in v.split("/", 1)[0]


def check_project(root: str | os.PathLike[str], entry: str | None = None, store: PackageStore | None = None
                  ) -> dict[str, tuple[Diagnostic, ...]]:
    """Every document reachable by links from `entry` (default: the root's index document; with none, every
    document in the folder), with its problems: compile errors and broken links. Documents are visited in
    breadth-first order; at most MAX_DOCUMENTS."""
    checker = Checker(Path(root), store)
    start = entry or default_entry(checker.root)
    queue: deque[str] = deque(
        [start] if start else [e.path for e in list_documents(checker.root).entries if e.kind == "doc"]
    )
    results: dict[str, tuple[Diagnostic, ...]] = {}
    while queue and len(results) < MAX_DOCUMENTS:
        document = queue.popleft()
        if document in results:
            continue
        document = checker.store.canonical(document)  # a package: its entrypoint
        if document in results:
            continue
        _, outcome = compile_document(checker.store, document, snapshot=recorded(checker.root, document))
        if outcome.markdown is None:
            if len(outcome.diagnostics) == 1 and outcome.diagnostics[0].hint == ENCRYPTED_HINT:
                # R6.4: an encrypted package cannot be checked without its key; that is not a problem of the project
                results[document] = (Diagnostic(LOCKED, "an encrypted package: not checked (no key)", document,
                                                severity="info"),)
                continue
            results[document] = outcome.diagnostics
            continue
        results[document] = outcome.diagnostics + checker.check(document, outcome.markdown)
        page = checker.page(document, outcome.markdown)
        for _, target in page.links if page else ():
            if target.kind == "document":
                path = checker.document_path(target)
                if path is not None and is_document(path) and path not in results:
                    queue.append(path)
    return results


# --- R20.6 links a move would break -----------------------------------------------------------------------------

@dataclass(frozen=True)
class LinkAcross:
    document: str  # the document holding the link (root-relative; a package's own path for its pages)
    written: str  # the link as written (a Markdown link or image), or the path mdq read (an import, [[link]], ...)
    target: str  # root-relative path it leads to now


def _under(path: str, top: str) -> bool:
    return path == top or path.startswith(f"{top}/")


def _still_leads(written: str, target: str, document: str, new_document: str, from_mdq: bool) -> bool:
    """True if a link of `document`, written `written` and leading to `target`, still leads there when the document
    is at `new_document` (a link written relative to the document)."""
    if from_mdq:
        written = posixpath.relpath(target, folder_of(document) or ".")  # mdq reports the path it read
    path = unquote(written.split("#", 1)[0].split("?", 1)[0])
    return posixpath.normpath(posixpath.join(folder_of(new_document), path)) == target


def links_across(root: str | os.PathLike[str], moved: str, store: PackageStore | None = None,
                 limit: int = MAX_DOCUMENTS, folder: str | None = None) -> tuple[tuple[LinkAcross, ...], bool]:
    """The links that cross the edge of `moved` (a file or folder about to move): from a document outside it to a
    path inside it, or from a document inside it to a path outside it. Those are the links a move would break,
    since links are relative to their document. Links written from the project's top (`/x.md`) are left out: a move
    does not change them. Covers Markdown links and images and everything mdq reads (imports, `[[links]]`, embeds,
    metadata files). With `folder` (where `moved` goes), links of moved documents that still lead to the same place
    from there are left out. Returns (links, complete): complete is False when only the first `limit` documents
    were read."""
    checker = Checker(Path(root), store)
    documents = [e.path for e in list_documents(checker.root).entries if e.kind in ("doc", "package")]
    found: list[LinkAcross] = []
    for document in documents[:limit]:
        shown, outcome = compile_document(checker.store, document, snapshot=recorded(checker.root, document))
        inside = _under(document, moved)
        new_document = None
        if inside and folder is not None:
            new_document = posixpath.join(folder, posixpath.relpath(document, folder_of(moved) or "."))
        candidates: list[tuple[str, str]] = [
            (used, used) for used in outcome.uses if not used.startswith(f"{document}/")  # members move with it
        ]
        from_mdq = len(candidates)
        if outcome.markdown is not None:
            page = _analyse(shown, outcome.markdown)
            candidates += [(written, target.path.rstrip("/")) for written, target in page.links + page.images
                           if target.path and not written.startswith("/")
                           and target.kind in ("document", "image", "file")]
        by_target: dict[str, tuple[str, bool]] = {}  # one entry per target: as written in Markdown if it is there
        for i, (written, target) in enumerate(candidates):
            if target and (target not in by_target or i >= from_mdq):
                by_target[target] = (written, i < from_mdq)
        for target, (written, mdq_read) in by_target.items():
            if _under(target, moved) == inside:
                continue
            if new_document and _still_leads(written, target, document, new_document, mdq_read):
                continue
            found.append(LinkAcross(document, written, target))
    return tuple(found), len(documents) <= limit
