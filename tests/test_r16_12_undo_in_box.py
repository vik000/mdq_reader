"""R16.12 Cmd+Z in a block's text box undoes == and the other tools. They changed the text with setRangeText, which is
not in a text box's undo history, so Cmd+Z after == (Victor's Mac) did nothing. They are now typed changes."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nSome plain text here.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def box_of(w):
    from playwright.sync_api import expect
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    surface.locator(".kind-paragraph").click()
    p.keyboard.press("Enter")
    return surface, surface.locator("textarea.block-input")


@pytest.mark.browser
def test_undo_and_redo_a_highlight_in_the_box(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface, box = box_of(w)
    box.evaluate("(t) => t.setSelectionRange(5, 10)")
    surface.get_by_role("button", name="Highlight (Cmd+Shift+H)").click()
    expect(box).to_have_value("Some ==plain== text here.")
    box.press("ControlOrMeta+z")
    expect(box).to_have_value("Some plain text here.")
    box.press("ControlOrMeta+Shift+z")
    expect(box).to_have_value("Some ==plain== text here.")
    box.press("ControlOrMeta+z")
    box.press("Escape")
    expect(surface.locator("mark")).to_have_count(0)  # the file follows the box
    expect(surface.locator(".kind-paragraph p")).to_have_text("Some plain text here.")
    assert w.errors == []


@pytest.mark.browser
def test_undo_bold_and_a_highlight_off(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface, box = box_of(w)
    # R17.9 (edited on purpose): each tool is undone on its own. Under Playwright, Mac WebKit puts Cmd+B and the ==
    # that follows it into one undo step (its keys are not native events); by hand on the Mac they are two steps
    # (Victor, 2026-12-17), and so they are in WebKitGTK.
    box.evaluate("(t) => t.setSelectionRange(11, 15)")  # "text"
    box.press("ControlOrMeta+b")
    expect(box).to_have_value("Some plain **text** here.")
    box.press("ControlOrMeta+z")
    expect(box).to_have_value("Some plain text here.")
    box.evaluate("(t) => t.setSelectionRange(5, 10)")
    box.press("ControlOrMeta+Shift+h")
    expect(box).to_have_value("Some ==plain== text here.")
    box.press("ControlOrMeta+z")
    expect(box).to_have_value("Some plain text here.")
    box.press("Escape")
    expect(surface.locator(".kind-paragraph p")).to_have_text("Some plain text here.")
    assert w.errors == []
