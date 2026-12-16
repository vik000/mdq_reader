"""R16.7 Finding the layout tools (Victor's Mac run): the block menu (⋮⋮) offers the section tools on a heading and
"Put in 2 columns" on other blocks; Cmd+Shift+H on a selected block (not typing) says how to highlight."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = "# Notes\n\n## Part\n\nOne.\n\nTwo.\n\n## Other\n\nThree.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def menu(surface, block):
    block.hover()
    block.get_by_role("button", name="Block menu").first.click()
    return surface.get_by_role("listbox", name="Block menu")


@pytest.mark.browser
def test_the_block_menu_has_the_layout_tools(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    part = surface.locator(".kind-heading").filter(has=p.get_by_role("heading", name="Part", exact=True))
    menu(surface, part).get_by_role("option", name="Section in 2 columns").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(2)
    three = surface.locator(".kind-paragraph", has_text="Three.")
    menu(surface, three).get_by_role("option", name="Put in 2 columns").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(4)
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    text = (project / "index.md").read_text()
    assert outline(text)[1] is None
    assert "## Other\n\n:::columns\n::::column\nThree.\n::::\n::::column\n::::\n:::\n" in text
    assert w.errors == []


@pytest.mark.browser
def test_the_shortcut_on_a_selected_block_says_how(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-paragraph", has_text="One.").click()
    p.keyboard.press("ControlOrMeta+Shift+h")
    expect(p.locator("#mdqr-status")).to_contain_text("select words, then press Cmd+Shift+H")
    assert w.errors == []
