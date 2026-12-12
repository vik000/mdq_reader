"""markdown-it plugins for MDQ's rich constructs (R3). Used only by `render(..., rich=True)`.

mdq evaluates everything first (variables, `:::if`/`:::for`, imports, citations); with its `rich` export profile it
keeps the constructs below as written, and these plugins turn them into HTML elements with `mdq-` classes:

- `==text==`                      -> `<mark>` (R3.2)
- `> [!NOTE]` ... callouts        -> `<div class="mdq-callout mdq-callout-note">` (markdown-it's own `alerts`) (R3.2)
- `:::details {title="..."}`      -> `<details class="mdq-details"><summary>` (R3.3)
- `:::columns` / `::::column`     -> `<div class="mdq-columns">` / `<div class="mdq-column">` (R3.3)
- `:::vendor.name {...}` optional -> `<div class="mdq-ext" data-mdq-ext="vendor.name">`, body shown (R3.3)
- `$x$`, `$$x$$`                  -> `<span|div class="mdq-math">` holding the TeX as text (R3.5)
- a ```mermaid fence              -> `<pre class="mdq-mermaid">` holding the source as text (R3.6)

Maths and diagrams leave the server as text only. The page typesets them in the browser (static/rich.js) with
KaTeX and Mermaid bundled in static/vendor/; nothing in a document is ever executed.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from html import escape

from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.rules_block import StateBlock
from markdown_it.rules_inline import StateInline
from markdown_it.rules_inline.state_inline import Delimiter
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict
from mdit_py_plugins.dollarmath import dollarmath_plugin

__all__ = ["CALLOUTS", "rich_plugins"]

CALLOUTS = ("note", "tip", "important", "warning", "caution")


# --- ==highlight== (same delimiter rules as ~~strikethrough~~) -------------------------------------------------

_EQ = 0x3D  # "="


def _mark_tokenize(state: StateInline, silent: bool) -> bool:
    if silent or state.src[state.pos] != "=":
        return False
    scanned = state.scanDelims(state.pos, True)
    length = scanned.length
    if length < 2:
        return False
    if length % 2:
        token = state.push("text", "", 0)
        token.content = "="
        length -= 1
    for _ in range(0, length, 2):
        token = state.push("text", "", 0)
        token.content = "=="
        state.delimiters.append(Delimiter(marker=_EQ, length=0, token=len(state.tokens) - 1, end=-1,
                                          open=scanned.can_open, close=scanned.can_close))
    state.pos += scanned.length
    return True


def _mark_pairs(state: StateInline, delimiters: list[Delimiter]) -> None:
    lone: list[int] = []
    for start in delimiters:
        if start.marker != _EQ or start.end == -1:
            continue
        end = delimiters[start.end]
        for index, (kind, nesting) in ((start.token, ("mark_open", 1)), (end.token, ("mark_close", -1))):
            t = state.tokens[index]
            t.type, t.tag, t.nesting, t.markup, t.content = kind, "mark", nesting, "==", ""
        if state.tokens[end.token - 1].type == "text" and state.tokens[end.token - 1].content == "=":
            lone.append(end.token - 1)
    # an odd run `===` was split as `=` + `==`: move the single `=` after the closing tag
    while lone:
        i = lone.pop()
        j = i + 1
        while j < len(state.tokens) and state.tokens[j].type == "mark_close":
            j += 1
        j -= 1
        if i != j:
            state.tokens[i], state.tokens[j] = state.tokens[j], state.tokens[i]


def _mark_post(state: StateInline) -> None:
    _mark_pairs(state, state.delimiters)
    for meta in state.tokens_meta:
        if meta and "delimiters" in meta:
            _mark_pairs(state, meta["delimiters"])


def _mark_plugin(md: MarkdownIt) -> None:
    md.inline.ruler.before("emphasis", "mdq_mark", _mark_tokenize)
    md.inline.ruler2.before("emphasis", "mdq_mark", _mark_post)


# --- callouts ---------------------------------------------------------------------------------------------------


def _callout_plugin(md: MarkdownIt) -> None:
    """markdown-it-py (>= 4.1) parses GitHub alerts itself; give them the reader's own classes."""
    md.options["alerts"] = True

    def alert_open(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        kind = str(tokens[idx].meta.get("kind", "note")).lower()
        kind = kind if kind in CALLOUTS else "note"
        return f'<div class="mdq-callout mdq-callout-{kind}">\n'

    def alert_title_open(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict,
                         env: EnvType) -> str:
        return '<p class="mdq-callout-title">'

    md.add_render_rule("alert_open", alert_open)
    md.add_render_rule("alert_title_open", alert_title_open)


# --- ::: containers ---------------------------------------------------------------------------------------------

# MDQ containers (spec 6): 3+ colons at column zero, a name, optional {attributes}; the close fence has exactly
# the same number of colons, and a nested container uses MORE colons than its parent. mdq has already checked
# them (unknown names without optional="true" fail to compile), so this only recognises what it was given.
_OPEN = re.compile(r"(:{3,})([A-Za-z][\w.-]*)[ \t]*(\{.*\})?[ \t]*$")
_CODE_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)$")
_ATTR = re.compile(r'([A-Za-z_][\w.-]*)="((?:[^"\\]|\\.)*)"')


def _attributes(text: str | None) -> dict[str, str]:
    if not text:
        return {}
    return {k: re.sub(r"\\(.)", r"\1", v) for k, v in _ATTR.findall(text)}


def _container_rule(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    begin = state.bMarks[start]
    if state.tShift[start] != 0 or (begin > 0 and state.src[begin - 1] != "\n"):
        return False  # column zero of the real line only: not indented, not inside a quote or list item
    first = state.src[begin:state.eMarks[start]]
    m = _OPEN.match(first)
    if m is None:
        return False
    if silent:
        return True
    fence = m.group(1)
    close = start + 1
    code: str | None = None  # the opening run of a code fence we are inside: `:::` lines there are code
    while close < end:
        line = state.src[state.bMarks[close]:state.eMarks[close]]
        f = _CODE_FENCE.match(line)
        if code is not None:
            if f and f.group(1)[0] == code[0] and len(f.group(1)) >= len(code) and not f.group(2).strip():
                code = None
        elif f:
            code = f.group(1)
        elif state.tShift[close] == 0 and line.rstrip(" \t") == fence:
            break
        close += 1
    # no close fence: the container runs to the end of its parent (mdq would have refused it anyway)
    name, attrs = m.group(2), _attributes(m.group(3))
    token = state.push("mdq_container_open", "div", 1)
    token.info, token.meta, token.markup, token.map = name, attrs, fence, [start, close]
    old_parent, old_max = state.parentType, state.lineMax
    state.parentType = "mdq_container"  # type: ignore[assignment]
    state.lineMax = close
    state.md.block.tokenize(state, start + 1, close)
    state.parentType, state.lineMax = old_parent, old_max
    token = state.push("mdq_container_close", "div", -1)
    token.info, token.markup = name, fence
    state.line = min(close + 1, end)
    return True


def _container_open(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict,
                    env: EnvType) -> str:
    t = tokens[idx]
    if t.info == "details":
        title = " ".join(str(t.meta.get("title", "")).split()) or "Details"
        return f'<details class="mdq-details">\n<summary>{escape(title)}</summary>\n'
    if t.info == "columns":
        return '<div class="mdq-columns">\n'
    if t.info == "column":
        return '<div class="mdq-column">\n'
    return f'<div class="mdq-ext" data-mdq-ext="{escape(t.info, quote=True)}">\n'


def _container_close(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict,
                     env: EnvType) -> str:
    return "</details>\n" if tokens[idx].info == "details" else "</div>\n"


def _container_plugin(md: MarkdownIt) -> None:
    md.block.ruler.before("fence", "mdq_container", _container_rule,
                          {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.add_render_rule("mdq_container_open", _container_open)
    md.add_render_rule("mdq_container_close", _container_close)


# --- maths -----------------------------------------------------------------------------------------------------


def _math_html(content: str, options: dict[str, object]) -> str:
    return escape(content)  # the TeX source, as text; KaTeX typesets it in the browser


def _math_plugin(md: MarkdownIt) -> None:
    # The same inline rules as mdq's maths scan: no space just inside the `$`, no digit right after the closer
    # (so "$5 and $6" stays text), `$$...$$` allowed inline.
    dollarmath_plugin(md, allow_labels=False, allow_space=False, allow_digits=False, double_inline=True,
                      renderer=_math_html)

    def inline(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        return f'<span class="mdq-math">{escape(tokens[idx].content)}</span>'

    def display(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        return f'<div class="mdq-math mdq-math-display">{escape(tokens[idx].content.strip())}</div>\n'

    def inline_display(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict,
                       env: EnvType) -> str:
        # `$$x$$` inside a paragraph: display style, but a <span> (a <div> may not sit inside a <p>)
        return f'<span class="mdq-math mdq-math-display">{escape(tokens[idx].content.strip())}</span>'

    md.add_render_rule("math_inline", inline)
    md.add_render_rule("math_inline_double", inline_display)
    md.add_render_rule("math_block", display)


def _mermaid_plugin(md: MarkdownIt) -> None:
    default_fence = md.renderer.rules["fence"]

    def fence(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        t = tokens[idx]
        if t.info.strip().split(maxsplit=1)[:1] == ["mermaid"]:
            return f'<pre class="mdq-mermaid">{escape(t.content)}</pre>\n'
        return default_fence(tokens, idx, options, env)

    md.add_render_rule("fence", fence)


def rich_plugins(md: MarkdownIt) -> None:
    """Every rich construct above, on one MarkdownIt instance."""
    _callout_plugin(md)
    _mark_plugin(md)
    _container_plugin(md)
    _math_plugin(md)
    _mermaid_plugin(md)
