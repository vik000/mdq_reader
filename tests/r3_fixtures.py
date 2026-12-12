"""The shared R3 fixtures: documents in tests/fixtures/r3/ and what each must show, in both renderers.

`fixtures.json` lists one entry per document:
- `text`: strings that must be visible (tags stripped) in BOTH the rich and the plain rendering: no content is
  lost by either;
- `rich` / `plain`: HTML fragments each renderer must produce;
- `rich_profile`: HTML fragments the rich renderer produces only when mdq has its `rich` export profile (mdq E5.5);
  without it, mdq flattens these constructs itself and the plain expectations apply to both;
- `absent`: fragments neither rendering may contain.

Both renderings are also checked for being sanitised (no scripts, event handlers or javascript: URLs).
Every R3 feature adds its documents here; R3.7's gate runs them all.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path

from mdq_reader.host.mdq_adapter import compile_file, rich_profile_supported
from mdq_reader.render.html import render

ROOT = Path(__file__).parent / "fixtures" / "r3"

UNSAFE = re.compile(r"<script|<iframe|<object|<embed|<style|\son[a-z]+\s*=|javascript:|<foreignobject", re.IGNORECASE)


@dataclass(frozen=True)
class Fixture:
    file: str
    text: tuple[str, ...] = ()
    rich: tuple[str, ...] = ()
    plain: tuple[str, ...] = ()
    rich_profile: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    notes: str = field(default="", compare=False)


def load(*features: str) -> list[Fixture]:
    """The fixtures (all, or those whose file name starts with one of `features`, e.g. "r3_2")."""
    raw = json.loads((ROOT / "fixtures.json").read_text(encoding="utf-8"))
    out = [Fixture(**{k: tuple(v) if isinstance(v, list) else v for k, v in entry.items()}) for entry in raw]
    return [f for f in out if not features or f.file.startswith(features)]


def visible_text(html: str) -> str:
    """The text a reader sees, whitespace collapsed (good enough to check that words survive)."""
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())  # block elements end with a newline


def rendered(f: Fixture) -> tuple[str, str]:
    """(rich HTML, plain HTML) through the same path as the API: compile with mdq, then render."""
    out = []
    for rich in (True, False):
        outcome = compile_file(ROOT, f.file, rich=rich)
        assert outcome.ok, (f.file, outcome.diagnostics)
        out.append(render(outcome.markdown, document=f.file, rich=rich))
    return out[0], out[1]


def check(f: Fixture) -> None:
    rich, plain = rendered(f)
    for html, name in ((rich, "rich"), (plain, "plain")):
        assert not UNSAFE.search(html), (f.file, name, UNSAFE.search(html))
        text = visible_text(html)
        for t in f.text:
            assert t in text, (f.file, name, "missing text", t)
        for a in f.absent:
            assert a not in html, (f.file, name, "must not contain", a)
    for frag in f.rich:
        assert frag in rich, (f.file, "rich", frag)
    for frag in f.plain:
        assert frag in plain, (f.file, "plain", frag)
    if rich_profile_supported():
        for frag in f.rich_profile:
            assert frag in rich, (f.file, "rich (mdq rich profile)", frag)
