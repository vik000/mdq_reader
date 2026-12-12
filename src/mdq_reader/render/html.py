"""Markdown -> safe HTML. The only module that knows which renderer and sanitiser the reader uses.

Two steps, and the order matters:
1. markdown-it-py renders the Markdown that mdq exported (raw HTML allowed through, as CommonMark says).
2. nh3 (a Python binding to the Rust `ammonia` crate) removes everything not on an explicit allowlist:
   scripts, event handlers (`onerror=`), `javascript:` links, iframes, forms, styles, SVG...
Whatever the document contains, only step 2's output ever reaches a browser.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from html.parser import HTMLParser
from urllib.parse import urljoin

import nh3
from markdown_it import MarkdownIt
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

from mdq_reader.host.data import CalcBlockData
from mdq_reader.render.anchors import anchors
from mdq_reader.render.calc import ENV_KEY as CALC_ENV
from mdq_reader.render.calc import calc_plugin
from mdq_reader.render.links import folder_of, resolve
from mdq_reader.render.rich import CALLOUTS, rich_plugins

__all__ = ["element_ids", "references", "render"]



def _markdown_it(rich: bool) -> MarkdownIt:
    # "gfm-like": CommonMark + tables, strikethrough and autolinks (linkify).
    md = (
        MarkdownIt("gfm-like", {"html": True})
        .use(tasklists_plugin)  # "- [ ] x" -> disabled checkbox
        .use(footnote_plugin)  # "[^1]" references and definitions
    )
    if rich:
        md.use(rich_plugins)  # MDQ's rich constructs (R3): callouts, containers, maths, Mermaid...
    md.use(calc_plugin)  # ```calc source with its results, when the calc source toggle is on (R4.5)
    # id="first-week" on headings: mdq's portable slugs, so its [[toc]] and references work (R2.3)
    return md.use(anchors)


# Two renderers (R3.1). The plain one shows mdq's plain-Markdown fallbacks exactly as CommonMark/GFM would; the rich
# one also understands the constructs mdq's `rich` profile keeps. Both go through the same sanitiser.
_plain = _markdown_it(rich=False)
_rich = _markdown_it(rich=True)
_md = _rich  # for references(): the rich parser also finds links inside callouts and containers

_TAGS = nh3.ALLOWED_TAGS | {"input", "section", "tfoot"}

# Start from nh3's safe defaults and add only what the plugins above emit. `id` is needed for heading
# anchors, mdq's block anchors (<a id="...">) and footnote links.
_ATTRIBUTES = {k: set(v) for k, v in nh3.ALLOWED_ATTRIBUTES.items()}
for tag in ("h1", "h2", "h3", "h4", "h5", "h6", "a", "li", "sup"):
    _ATTRIBUTES.setdefault(tag, set()).add("id")
_ATTRIBUTES["input"] = {"type", "checked", "disabled"}
_ATTRIBUTES.setdefault("div", set()).add("data-mdq-ext")  # an extension container's name, shown as a label (R3.3)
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
    # R3.2 callouts
    "div": {"mdq-callout", *(f"mdq-callout-{kind}" for kind in CALLOUTS),
            "mdq-columns", "mdq-column", "mdq-ext",  # R3.3 containers
            "mdq-math", "mdq-math-display"},  # R3.5
    "p": {"mdq-callout-title"},
    "details": {"mdq-details"},
    "span": {"mdq-math", "mdq-math-display", "mdq-calc-result"},  # R3.5, R4.5
    "pre": {"mdq-mermaid", "mdq-calc"},  # R3.6 diagrams (source as text; drawn in the browser)  # R3.5 maths (TeX as text; typeset in the browser)
}

# Only `type="checkbox"` inputs survive; any other input type is dropped to a plain checkbox.
_FORCED = {"input": {"type": "checkbox", "disabled": "disabled"}}


def _is_local(src: str) -> bool:
    v = src.strip().lower()
    return not (v.startswith("//") or ":" in v.split("/", 1)[0])


def _attribute_filter(image_base: str | None, document: str | None) -> Callable[[str, str, str], str | None]:
    """Images may only point at local files (relative paths): a remote `src` would be fetched when the page is
    viewed, which leaks that the document was opened. Returning None drops the attribute.

    With `document` (its root-relative path), links and images are resolved against its folder by
    `links.resolve` (R2.2): other documents become `/view/...`, images `/doc/...`, and anything that leaves the
    root is dropped. Without it, `image_base` (a URL path ending in `/`) is joined to relative image sources,
    and links are left as written (the standalone page)."""
    folder = folder_of(document) if document is not None else None

    def keep(tag: str, attribute: str, value: str) -> str | None:
        if tag == "img" and attribute == "src":
            if not _is_local(value):
                return None
            if folder is not None:
                target = resolve(value, folder)
                return target.url if target.kind == "image" else None
            if image_base is not None:
                return urljoin(image_base, value.strip())
        if tag == "a" and attribute == "href" and folder is not None:
            return resolve(value, folder).url
        return value

    return keep


def render(markdown: str, image_base: str | None = None, document: str | None = None, *, rich: bool = False,
           calc: Sequence[CalcBlockData] = ()) -> str:
    """Render Markdown to HTML that is safe to insert into a page.

    `document`: the root-relative path of the document, for the reader page: links and images are resolved
    against its folder (see `render.links`). `image_base`: a URL path ending in `/` that relative image sources
    are resolved against, e.g. `/doc/handbook/` (ignored when `document` is given). Both None leave links and
    images as written (the standalone page uses `<base href>` instead).

    `rich`: also render MDQ's rich constructs (R3; see `render.rich`). False is the plain-Markdown fallback
    renderer: GFM only, for Markdown compiled with mdq's `gfm` profile.

    `calc`: mdq's calc results, shown next to the lines of ```calc blocks kept in the Markdown (R4.5)."""
    if not isinstance(markdown, str):
        raise TypeError("markdown must be a str")
    raw = (_rich if rich else _plain).render(markdown, {CALC_ENV: list(calc)})
    return nh3.clean(
        raw,
        tags=_TAGS,
        attributes=_ATTRIBUTES,
        allowed_classes=_CLASSES,
        set_tag_attribute_values=_FORCED,
        attribute_filter=_attribute_filter(image_base, document),
        filter_style_properties={"text-align"},
        link_rel="noopener noreferrer",
    )


class _Collector(HTMLParser):
    """Collects `<a href>`, `<img src>` and every `id` from a piece of HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: list[tuple[str, str]] = []
        self.ids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: v for k, v in attrs if v is not None}
        if tag == "a" and "href" in values:
            self.refs.append(("a", values["href"]))
        elif tag == "img" and "src" in values:
            self.refs.append(("img", values["src"]))
        if "id" in values:
            self.ids.append(values["id"])


def references(markdown: str) -> list[tuple[str, str]]:
    """Every link and image in `markdown` as written, in order: `("a", href)` or `("img", src)`, including those
    in raw HTML. For the broken-link check (R2.5), which resolves them with `links.resolve`."""
    found: list[tuple[str, str]] = []

    def raw_html(content: str) -> None:
        c = _Collector()
        c.feed(content)
        c.close()
        found.extend(c.refs)

    for token in _md.parse(markdown):
        if token.type == "html_block":
            raw_html(token.content)
        for child in token.children or []:
            if child.type == "link_open" and child.attrGet("href") is not None:
                found.append(("a", str(child.attrGet("href"))))
            elif child.type == "image" and child.attrGet("src") is not None:
                found.append(("img", str(child.attrGet("src"))))
            elif child.type == "html_inline":
                raw_html(child.content)
    return found


def element_ids(html: str) -> set[str]:
    """Every `id` in rendered HTML: the places a `#fragment` can land on."""
    c = _Collector()
    c.feed(html)
    c.close()
    return set(c.ids)
