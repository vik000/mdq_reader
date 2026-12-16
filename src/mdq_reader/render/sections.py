"""R17.6: the headings of a source file and the exact text of a heading's section, for embeds (`![[doc#Heading]]`).

mdq gives the blocks (its outline: which blocks are headings, and their lines); this module reads each heading's
level and visible text with the same Markdown parser the renderer uses. The visible text is what an embed names
(MDQ spec 3.1: inline markup stripped, NFC, whitespace collapsed; the FIRST matching heading wins). A section runs
from its heading to the line before the next heading of the same or a higher level (or the end of the file); a
whole-document embed is the file without its front matter. Text is sliced from the file as it is: nothing is
rebuilt, so Unembed copies exactly what the file holds.
"""
from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from markdown_it import MarkdownIt

from mdq_reader.render.anchors import slugify

__all__ = ["Heading", "headings", "section"]

_MD = MarkdownIt("commonmark")


@dataclass(frozen=True)
class Heading:
    level: int
    title: str  # the visible text, as an embed names it
    anchor: str  # the portable slug (without the -2, -3 of later duplicates)
    line: int  # 1-based
    end_line: int  # the section's last line that is not blank


def _visible(text: str) -> str:
    out: list[str] = []
    for token in _MD.parseInline(text):
        for child in token.children or []:
            if child.type in ("text", "code_inline"):
                out.append(child.content)
            elif child.type in ("softbreak", "hardbreak"):
                out.append(" ")
            elif child.type == "image":
                out.append("".join(c.content for c in child.children or [] if c.type == "text"))
    return " ".join(unicodedata.normalize("NFC", "".join(out)).split())


def headings(text: str, blocks: Sequence[object]) -> list[Heading]:
    """The headings among `blocks` (mdq's outline of `text`), in order, each with its section's lines."""
    lines = text.split("\n")
    found: list[tuple[int, str, int]] = []
    for b in blocks:
        if getattr(b, "kind", None) != "heading":
            continue
        own = "\n".join(lines[b.start_line - 1:b.end_line])  # type: ignore[attr-defined]
        tokens = _MD.parse(own)
        opened = next((t for t in tokens if t.type == "heading_open"), None)
        inline = next((t for t in tokens if t.type == "inline"), None)
        if opened is None or inline is None:
            continue  # inside a quote or list: not a heading an embed can name
        found.append((int(opened.tag[1]), _visible(inline.content), b.start_line))  # type: ignore[attr-defined]
    out: list[Heading] = []
    for i, (level, title, line) in enumerate(found):
        end = len(lines)
        for nxt_level, _, nxt_line in found[i + 1:]:
            if nxt_level <= level:
                end = nxt_line - 1
                break
        while end > line and lines[end - 1].strip() == "":
            end -= 1
        out.append(Heading(level, title, slugify(title), line, end))
    return out


def section(text: str, blocks: Sequence[object], title: str | None) -> str | None:
    """The exact text an embed of `title` takes from `text` (None: no heading has that visible text). Without a
    title: the whole file without its front matter (and the blank lines after it)."""
    lines = text.split("\n")
    if title is None:
        start = 0
        for b in blocks:
            if getattr(b, "kind", None) == "front_matter":
                start = b.end_line  # type: ignore[attr-defined]
        body = lines[start:]
        while body and body[0].strip() == "":
            body.pop(0)
        while body and body[-1].strip() == "":
            body.pop()
        return "\n".join(body)
    wanted = " ".join(unicodedata.normalize("NFC", title).split())
    for h in headings(text, blocks):
        if h.title == wanted:
            return "\n".join(lines[h.line - 1:h.end_line])
    return None
