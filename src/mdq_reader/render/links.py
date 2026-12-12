"""Where a link or image in a rendered document points, and the URL the reader page uses for it (R2.2).

mdq exports links relative to the document that was compiled (it rebases the links of imported files), so a
relative link is resolved against that document's folder. The result is always root-relative: a link that
climbs above the root is dropped instead of guessed at.

    #anchor                  -> "anchor"    kept as written (a place in the same document)
    other.md#x, ../a.mdq     -> "document"  /view/<root-relative path>#x   (the page opens it in the reader)
    folder/                  -> "document"  /view/folder/                  (its index document)
    pic.png, ../img/a.svg    -> "image"     /doc/<root-relative path>      (served by GET /doc/, images only)
    data.yaml, refs.bib      -> "file"      /source/<root-relative path>   (the page shows its text, R2.4)
    https:, mailto:          -> "external"  kept; the page opens them outside the reader
    ../../outside, javascript:, //host -> "invalid"  dropped
A leading `/` means the project root (`/guides/setup.md`), as in most wikis.
"""
from __future__ import annotations

import posixpath
from dataclasses import dataclass
from urllib.parse import quote, unquote

from mdq_reader.host.project import is_document

__all__ = ["DOC_PREFIX", "EXTERNAL_SCHEMES", "IMAGE_SUFFIXES", "SOURCE_PREFIX", "VIEW_PREFIX", "Target", "folder_of", "resolve"]

VIEW_PREFIX = "/view/"
DOC_PREFIX = "/doc/"
SOURCE_PREFIX = "/source/"
EXTERNAL_SCHEMES = ("http", "https", "mailto")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg")


@dataclass(frozen=True)
class Target:
    kind: str  # "anchor" | "document" | "image" | "file" | "external" | "invalid"
    path: str | None = None  # root-relative, decoded (document, image, file); "" + trailing "/" for folders
    fragment: str | None = None  # without "#", as written (still percent-encoded)
    url: str | None = None  # what the page's href/src becomes; None = drop the attribute


def folder_of(document: str) -> str:
    """The root-relative folder of a root-relative document path ("" for the root)."""
    folder = posixpath.dirname(posixpath.normpath(document.strip("/")))
    return "" if folder in ("", ".") else folder


def _scheme(href: str) -> str | None:
    head = href.split("/", 1)[0]
    if ":" not in head:
        return None
    scheme = head.split(":", 1)[0]
    return scheme.lower()


def resolve(href: str, folder: str) -> Target:
    """Classify `href`, written in a document in root-relative `folder`, and give the URL the page uses."""
    href = href.strip()
    if href.startswith("#"):
        return Target("anchor", fragment=href[1:], url=href)
    if href.startswith("//"):
        return Target("invalid")  # protocol-relative: another host
    scheme = _scheme(href)
    if scheme is not None:
        return Target("external", url=href) if scheme in EXTERNAL_SCHEMES else Target("invalid")

    raw, _, fragment = href.partition("#")
    raw = raw.split("?", 1)[0]
    if not raw:
        return Target("anchor", fragment=fragment, url=f"#{fragment}")  # "?x#y" or "": same document
    decoded = unquote(raw)
    if "\\" in decoded or "\0" in decoded:
        return Target("invalid")
    is_folder = decoded.endswith("/")
    joined = decoded.lstrip("/") if decoded.startswith("/") else posixpath.join(folder, decoded)
    path = posixpath.normpath(joined) if joined else "."
    if path == ".." or path.startswith(("../", "/")):
        return Target("invalid")  # climbs above the root
    if path == ".":
        path = ""
    frag = f"#{fragment}" if fragment else ""
    if is_folder or path == "":
        folder_path = f"{path}/" if path else ""
        return Target("document", folder_path, fragment or None, f"{VIEW_PREFIX}{quote(folder_path)}{frag}")
    lower = path.lower()
    if is_document(lower):
        return Target("document", path, fragment or None, f"{VIEW_PREFIX}{quote(path)}{frag}")
    if lower.endswith(IMAGE_SUFFIXES):
        return Target("image", path, fragment or None, f"{DOC_PREFIX}{quote(path)}")
    return Target("file", path, fragment or None, f"{SOURCE_PREFIX}{quote(path)}")
