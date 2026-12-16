"""R16.0 Plan: the layout tools rely on mdq's outline for containers (name, attributes, lines, nesting) and on its
rule that a nested container uses more colons than its parent."""
from __future__ import annotations

from pathlib import Path

from mdq_reader.host.mdq_adapter import outline

REPO = Path(__file__).resolve().parents[1]


def test_the_outline_gives_containers_with_their_nesting():
    text = ':::columns\n::::column\n:::::details {title="A \\"quoted\\" title"}\nx\n:::::\n::::\n:::\n'
    blocks, problem = outline(text)
    assert problem is None
    assert [(b.kind, b.name, b.start_line, b.end_line, b.parent) for b in blocks] == [
        ("container", "columns", 1, 7, None), ("container", "column", 2, 6, 0),
        ("container", "details", 3, 5, 1), ("paragraph", None, 4, 4, 2)]
    assert dict(blocks[2].attrs) == {"title": 'A "quoted" title'}


def test_a_nested_container_needs_more_colons_than_its_parent():
    blocks, problem = outline(":::columns\n::::column\n:::details\nx\n:::\n::::\n:::\n")
    assert blocks == () and problem is not None


def test_a_callout_is_a_quote_in_the_outline():
    blocks, problem = outline("> [!NOTE]\n> Body\n>\n> - one\n")
    assert problem is None
    assert [(b.kind, b.start_line) for b in blocks] == [("paragraph", 1), ("paragraph", 4)]


def test_the_roadmap_lists_r16():
    roadmap = (REPO / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
    assert "## R16 features (Roadmap 2: Layout blocks)" in roadmap
    assert "| R15 Block editor | done (PR 146) |" in roadmap
