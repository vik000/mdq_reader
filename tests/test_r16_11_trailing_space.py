"""R16.11 Spaces stay outside the marks. A Mac double click selects a word WITH the space after it; == then wrote
`==an encrypted ==package`, which is not a highlight (a mark must touch its text), so nothing was highlighted. The
spaces at the ends of a selection now stay outside == (and outside **, * and ` from the shortcuts)."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nan encrypted package here.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def toggle(p, text, a, b):
    return p.evaluate("([t, a, b]) => import('/static/layout.js').then((m) => m.toggleHighlight(t, a, b))", [text, a, b])


@pytest.mark.browser
def test_spaces_stay_outside_the_marks(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    assert toggle(p, "an encrypted package", 0, 13)["text"] == "==an encrypted== package"
    assert toggle(p, "a  word  b", 1, 8)["text"] == "a  ==word==  b"
    on = toggle(p, "an encrypted package", 0, 13)
    assert toggle(p, on["text"], on["a"], on["b"])["text"] == "an encrypted package"  # and off again


@pytest.mark.browser
def test_highlight_and_bold_with_a_trailing_space_render(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    surface.locator(".kind-paragraph").click()
    p.keyboard.press("Enter")
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(0, 13)")  # "an encrypted " with the space, as a Mac double click
    surface.get_by_role("button", name="Highlight (Cmd+Shift+H)").click()
    expect(box).to_have_value("==an encrypted== package here.")
    box.evaluate("(t) => t.setSelectionRange(17, 25)")  # " package" with the space before it
    box.press("ControlOrMeta+b")
    expect(box).to_have_value("==an encrypted== **package** here.")
    box.press("Escape")
    expect(surface.locator("mark")).to_have_text("an encrypted")
    expect(surface.locator(".kind-paragraph strong")).to_have_text("package")
    assert w.errors == []
