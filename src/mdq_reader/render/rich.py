"""markdown-it plugins for MDQ's rich constructs (R3). Used only by `render(..., rich=True)`.

mdq evaluates everything first (variables, `:::if`/`:::for`, imports, citations); with its `rich` export profile it
keeps the constructs below as written, and these plugins turn them into HTML elements with `mdq-` classes:

- `==text==`                      -> `<mark>` (R3.2)
- `> [!NOTE]` ... callouts        -> `<div class="mdq-callout mdq-callout-note">` (markdown-it's own `alerts`) (R3.2)
"""
from __future__ import annotations

from collections.abc import Sequence

from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.rules_inline import StateInline
from markdown_it.rules_inline.state_inline import Delimiter
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict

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


def rich_plugins(md: MarkdownIt) -> None:
    """Every rich construct above, on one MarkdownIt instance."""
    _callout_plugin(md)
    _mark_plugin(md)
