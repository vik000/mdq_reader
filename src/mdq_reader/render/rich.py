"""markdown-it plugins for MDQ's rich constructs (R3). Used only by `render(..., rich=True)`.

mdq evaluates everything first (variables, `:::if`/`:::for`, imports, citations); with its `rich` export profile it
keeps the rich constructs as written, and these plugins turn them into HTML elements with `mdq-` classes.
Constructs are added feature by feature (R3.2-R3.6).
"""
from __future__ import annotations

from markdown_it import MarkdownIt

__all__ = ["rich_plugins"]


def rich_plugins(md: MarkdownIt) -> None:
    """Every rich construct, on one MarkdownIt instance."""
