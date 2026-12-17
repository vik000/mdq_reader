"""R18.7 Hover feedback. Victor (testing R18): nothing showed when the pointer was over a file or a menu item. Files,
folders, the activity bar and menu items now get a background on hover, in both themes, clearly apart from the pane
behind them."""
from __future__ import annotations

import pytest

BG = "(el) => getComputedStyle(el).backgroundColor"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text("# Home\n\nText.\n")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "a.md").write_text("# A\n")
    return tmp_path


def changes_on_hover(p, locator):
    locator.scroll_into_view_if_needed()
    p.mouse.move(0, 0)
    p.wait_for_timeout(150)
    before = locator.evaluate(BG)
    locator.hover()
    p.wait_for_timeout(150)  # the 80 ms transition
    after = locator.evaluate(BG)
    return before != after and after not in ("rgba(0, 0, 0, 0)", "transparent")


@pytest.mark.browser
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_files_folders_and_menus_show_hover(serve, open_page, project, theme):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
    tree = p.locator("#mdqr-tree")
    assert changes_on_hover(p, tree.locator("summary").first), "folder"
    assert changes_on_hover(p, tree.locator("button.file").first), "file"
    assert changes_on_hover(p, p.locator(".activity button").first), "activity bar"
    # the block menu (⋮⋮) of an unlocked page
    p.locator("#mdqr-lock").click()
    block = p.locator("#mdqr-blocks .kind-paragraph").first
    block.hover()
    block.get_by_role("button", name="Block menu").click()
    item = p.locator(".insert-menu button").nth(1)
    expect(item).to_be_visible()
    assert changes_on_hover(p, item), "menu item"
    assert w.errors == []
