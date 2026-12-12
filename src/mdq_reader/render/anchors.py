"""Heading ids that match mdq's anchors (R2.3).

mdq writes the table of contents (`[[toc]]`) and heading references (`[[other.md#Heading]]`) as links to
"portable" slugs, defined in the MDQ spec (extended-markdown.md, heading anchors):

1. take the heading's visible text (inline markup stripped), Unicode NFC;
2. apply Unicode default case folding (`str.casefold()`: "Straße" -> "strasse");
3. keep letters, numbers, combining marks, `-` and `_`; replace each run of anything else with one `-`;
4. trim `-` at both ends; an empty result is `section`;
5. within one output file, the 2nd use of a slug becomes `slug-2`, then `slug-3`, ...; block ids written by the
   author (`^golden-rule`, exported as `<a id="golden-rule">`) are reserved and never reused.

The page must give headings exactly these ids or those links go nowhere, so this replaces the GitHub-style
slugs of mdit-py-plugins' anchors plugin (which drops accents differently and numbers duplicates from -1).
"""
from __future__ import annotations

import re
import unicodedata

from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token

__all__ = ["anchors", "dedupe", "slugify"]

_KEEP_CATEGORIES = ("L", "N", "M")  # letters, numbers, combining marks (first letter of the category)
# An author's block anchor as mdq exports it, in raw HTML: <a id="golden-rule"></a>
_HTML_ID = re.compile(r"""<a\s+id\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def slugify(text: str) -> str:
    """The portable slug of a heading's plain text (steps 1-4 above)."""
    out: list[str] = []
    pending = False
    for ch in unicodedata.normalize("NFC", text).casefold():
        if ch in "-_" or unicodedata.category(ch)[0] in _KEEP_CATEGORIES:
            if pending and out:
                out.append("-")
            pending = False
            out.append(ch)
        else:
            pending = True
    slug = "".join(out).strip("-")
    return slug or "section"


def dedupe(slugs: list[str], reserved: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Step 5: later duplicates get -2, -3, ...; `reserved` ids are never handed out."""
    used = set(reserved)
    out = []
    for base in slugs:
        candidate, k = base, 1
        while candidate in used:
            k += 1
            candidate = f"{base}-{k}"
        used.add(candidate)
        out.append(candidate)
    return out


def _plain_text(inline: Token) -> str:
    """The visible text of a heading: text and code spans, image alt text, line breaks as spaces."""
    parts: list[str] = []
    for child in inline.children or []:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            parts.append(" ")
        elif child.type == "image":
            parts.append("".join(c.content for c in child.children or [] if c.type == "text"))
    return " ".join("".join(parts).split())


def _anchors_rule(state: StateCore) -> None:
    reserved: set[str] = set()
    for token in state.tokens:
        if token.type == "html_block":
            reserved.update(_HTML_ID.findall(token.content))
        elif token.type == "inline":
            for child in token.children or []:
                if child.type == "html_inline":
                    reserved.update(_HTML_ID.findall(child.content))
    headings = [i for i, t in enumerate(state.tokens) if t.type == "heading_open"]
    slugs = dedupe([slugify(_plain_text(state.tokens[i + 1])) for i in headings], reserved)
    for i, slug in zip(headings, slugs, strict=True):
        state.tokens[i].attrSet("id", slug)


def anchors(md: MarkdownIt) -> None:
    """markdown-it plugin: give every heading its portable id."""
    md.core.ruler.push("mdq_anchors", _anchors_rule)
