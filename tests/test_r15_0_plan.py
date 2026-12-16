"""R15.0 Plan: the reader reads a file's block outline from mdq (E8.1h, `mdq.outline`) through the adapter."""
from __future__ import annotations

from pathlib import Path

from mdq_reader.host.mdq_adapter import outline

REPO = Path(__file__).resolve().parents[1]


def test_the_adapter_gives_the_blocks():
    text = "---\ntitle: T\n---\n# {{document.title}}\n\n:::note\nInside\n:::\n"
    blocks, problem = outline(text)
    assert problem is None
    assert [(b.kind, b.start_line, b.end_line) for b in blocks] == [
        ("front_matter", 1, 3), ("heading", 4, 4), ("container", 6, 8), ("paragraph", 7, 7)]
    assert text[blocks[1].start:blocks[1].end] == "# {{document.title}}"
    assert blocks[3].parent == 2 and blocks[2].name == "note"


def test_a_syntax_error_is_a_problem_not_an_exception():
    blocks, problem = outline("# A\n\n:::note\nunclosed\n")
    assert blocks == () and problem is not None and problem.line == 3


def test_every_sample_has_an_outline():
    for path in sorted((REPO / "samples").rglob("*.md*")):
        if path.suffix not in (".md", ".mdq") or path.name == "README.md" or "12-package-problems" in str(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, IsADirectoryError):
            continue
        blocks, problem = outline(text)
        if problem is None:
            for b in blocks:
                assert 0 <= b.start <= b.end <= len(text)
