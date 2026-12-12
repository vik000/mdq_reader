"""Calc blocks shown with their results (R4.5, the calc source toggle).

With the toggle on, mdq keeps each ```calc block's source in the exported Markdown. This plugin renders such a
fence as `<pre class="mdq-calc">`: the source as text, and after each assignment the result mdq computed for that
line (`= 1710 EUR`). The results come from mdq's evaluation (`CalcBlockData`), matched to the fence by its exact
source text and in document order; nothing is evaluated here. A fence that matches no block shows its source only.
"""
from __future__ import annotations

from collections.abc import Sequence
from html import escape

from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict

from mdq_reader.host.data import CalcBlockData

__all__ = ["ENV_KEY", "calc_plugin"]

ENV_KEY = "mdq_calc_blocks"  # markdown-it `env` key holding the unused CalcBlockData, in document order


def _take(env: EnvType, content: str) -> CalcBlockData | None:
    blocks: list[CalcBlockData] = env.get(ENV_KEY, [])
    for i, b in enumerate(blocks):
        if b.source.rstrip("\n") == content.rstrip("\n"):
            return blocks.pop(i)
    return None


def calc_plugin(md: MarkdownIt) -> None:
    previous = md.renderer.rules["fence"]

    def fence(self: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        t = tokens[idx]
        if t.info.strip().split(maxsplit=1)[:1] != ["calc"]:
            return previous(tokens, idx, options, env)
        block = _take(env, t.content)
        by_line: dict[int, str] = {}
        if block is not None:
            for r in block.results:
                by_line.setdefault(r.line - block.line - 1, r.display)  # 0-based line inside the block
        lines = t.content.rstrip("\n").split("\n")
        out = []
        for i, line in enumerate(lines):
            text = escape(line)
            if i in by_line:
                text += f'<span class="mdq-calc-result"> = {escape(by_line[i])}</span>'
            out.append(text)
        return '<pre class="mdq-calc"><code>' + "\n".join(out) + "</code></pre>\n"

    md.add_render_rule("fence", fence)
