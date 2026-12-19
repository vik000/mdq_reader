"""R12.10 Distinct activity bar icons (Victor, 2026-12-15): Projects = stacked layers, Explorer = a hierarchy diagram.
Files (a page with a folded corner and a "+") comes with its pane in R15."""
from __future__ import annotations

import re
from pathlib import Path

INDEX = Path(__file__).resolve().parents[1] / "src" / "mdq_reader" / "static" / "index.html"


def icon(view: str) -> str:
    html = INDEX.read_text(encoding="utf-8")
    button = re.search(rf'<button[^>]*data-view="{view}".*?</button>', html, re.DOTALL)
    assert button, view
    return re.search(r'<path d="([^"]+)"', button.group(0)).group(1)


def test_projects_is_stacked_layers():
    assert icon("projects") == "M12 3l9 5-9 5-9-5z"  # R20.1: the board-10 layers icon


def test_explorer_is_a_hierarchy():
    # R20.1: the Explorer is now "Files", drawn as a folder (board 10 of the UX wireframe)
    assert icon("explorer") == "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"


def test_the_icons_differ_from_each_other_and_from_the_tree():
    explorer_js = (INDEX.parent / "explorer.js").read_text(encoding="utf-8")
    assert icon("projects") != icon("explorer")
    assert icon("projects") not in explorer_js  # R20.1: Files shares the tree's folder icon on purpose
