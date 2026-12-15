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
    assert icon("projects") == "M12 3 2 8l10 5 10-5zM2 12.5l10 5 10-5M2 17l10 5 10-5"


def test_explorer_is_a_hierarchy():
    assert icon("explorer") == "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4"


def test_the_icons_differ_from_each_other_and_from_the_tree():
    explorer_js = (INDEX.parent / "explorer.js").read_text(encoding="utf-8")
    assert icon("projects") != icon("explorer")
    for d in (icon("projects"), icon("explorer")):
        assert d not in explorer_js
