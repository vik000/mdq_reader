"""Markdown -> safe HTML. The only module that knows which renderer and sanitiser the reader uses.

Two steps, and the order matters:
1. markdown-it-py renders the Markdown that mdq exported (raw HTML allowed through, as CommonMark says).
2. nh3 (a Python binding to the Rust `ammonia` crate) removes everything not on an explicit allowlist:
   scripts, event handlers (`onerror=`), `javascript:` links, iframes, forms, styles, SVG...
Whatever the document contains, only step 2's output ever reaches a browser.
"""
from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urljoin

import nh3
from markdown_it import MarkdownIt
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

__all__ = ["render"]

# "gfm-like": CommonMark + tables, strikethrough and autolinks (linkify).
_md = (
    MarkdownIt("gfm-like", {"html": True})
    .use(tasklists_plugin)  # "- [ ] x" -> disabled checkbox
    .use(footnote_plugin)  # "[^1]" references and definitions
    .use(anchors_plugin, max_level=6)  # id="first-week" on headings, so mdq's [[toc]] links work
)

_TAGS = nh3.ALLOWED_TAGS | {"input", "section", "tfoot"}

# Start from nh3's safe defaults and add only what the plugins above emit. `id` is needed for heading
# anchors, mdq's block anchors (<a id="...">) and footnote links.
_ATTRIBUTES = {k: set(v) for k, v in nh3.ALLOWED_ATTRIBUTES.items()}
for tag in ("h1", "h2", "h3", "h4", "h5", "h6", "a", "li", "sup"):
    _ATTRIBUTES.setdefault(tag, set()).add("id")
_ATTRIBUTES["input"] = {"type", "checked", "disabled"}
_ATTRIBUTES.setdefault("th", set()).add("style")  # markdown-it writes table alignment as style="text-align:..."
_ATTRIBUTES.setdefault("td", set()).add("style")

_CLASSES = {
    "ul": {"contains-task-list"},
    "li": {"task-list-item", "footnote-item"},
    "input": {"task-list-item-checkbox"},
    "section": {"footnotes"},
    "hr": {"footnotes-sep"},
    "ol": {"footnotes-list"},
    "sup": {"footnote-ref"},
    "a": {"footnote-backref"},
}

# Only `type="checkbox"` inputs survive; any other input type is dropped to a plain checkbox.
_FORCED = {"input": {"type": "checkbox", "disabled": "disabled"}}


def _is_local(src: str) -> bool:
    v = src.strip().lower()
    return not (v.startswith("//") or ":" in v.split("/", 1)[0])


def _attribute_filter(image_base: str | None) -> Callable[[str, str, str], str | None]:
    """Images may only point at local files (relative paths): a remote `src` would be fetched when the page is
    viewed, which leaks that the document was opened. With `image_base`, relative sources are resolved against
    it (the server's /doc/ URL of the document's folder). Returning None drops the attribute."""

    def keep(tag: str, attribute: str, value: str) -> str | None:
        if tag == "img" and attribute == "src":
            if not _is_local(value):
                return None
            if image_base is not None:
                return urljoin(image_base, value.strip())
        return value

    return keep


def render(markdown: str, image_base: str | None = None) -> str:
    """Render Markdown to HTML that is safe to insert into a page.

    `image_base`: a URL path ending in `/` that relative image sources are resolved against, e.g.
    `/doc/handbook/`. None leaves them as written (the standalone page uses `<base href>` instead)."""
    if not isinstance(markdown, str):
        raise TypeError("markdown must be a str")
    raw = _md.render(markdown)
    return nh3.clean(
        raw,
        tags=_TAGS,
        attributes=_ATTRIBUTES,
        allowed_classes=_CLASSES,
        set_tag_attribute_values=_FORCED,
        attribute_filter=_attribute_filter(image_base),
        filter_style_properties={"text-align"},
        link_rel="noopener noreferrer",
    )
