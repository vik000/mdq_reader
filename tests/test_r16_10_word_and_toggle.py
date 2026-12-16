"""R16.10 Double-clicked words and new toggles (Victor's Mac). A double click on a word of a block opens its text box
with THAT word selected, so == (or Cmd+Shift+H) highlights it; before, the box opened with the cursor at the end and
== added "====" there. With no selection, == highlights the word at the cursor. A toggle or columns picked from the
insert menu (or "/toggle") is drawn as a toggle at once and the cursor waits inside it, instead of showing its
`:::details` text."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = "# Notes\n\nA plain word and **plain** again.\n"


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


def save(p, project):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    text = (project / "index.md").read_text()
    _, problem = outline(text)
    assert problem is None, (text, problem)
    return text


@pytest.mark.browser
def test_a_double_clicked_word_is_selected_and_highlighted(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    surface.locator(".kind-paragraph strong").dblclick()  # the second "plain"
    box = surface.locator("textarea.block-input")
    expect(box).to_have_value(DOC.splitlines()[2])
    assert box.evaluate("(t) => t.value.slice(t.selectionStart, t.selectionEnd)") == "plain"
    assert box.evaluate("(t) => t.selectionStart") == DOC.splitlines()[2].index("**plain") + 2
    surface.get_by_role("button", name="Highlight (Cmd+Shift+H)").click()
    expect(box).to_have_value("A plain word and **==plain==** again.")
    assert w.errors == []


@pytest.mark.browser
def test_with_no_selection_the_word_at_the_cursor(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    surface.locator(".kind-paragraph").click()
    w.page.keyboard.press("Enter")  # types in the selected block
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(4, 4)")  # inside "plain"
    box.press("ControlOrMeta+Shift+h")
    expect(box).to_have_value("A ==plain== word and **plain** again.")
    box.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")  # after the full stop: no word
    box.press("ControlOrMeta+Shift+h")
    expect(box).to_have_value("A ==plain== word and **plain** again.====")
    assert box.evaluate("(t) => t.selectionStart") == len("A ==plain== word and **plain** again.==")
    assert w.errors == []


@pytest.mark.browser
def test_slash_toggle_is_drawn_and_typed_in(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    surface.get_by_role("button", name="Add a block at the end").click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type("/toggle")
    w.page.keyboard.press("Enter")
    toggle = surface.locator('[data-name="details"]')
    expect(toggle.locator("textarea.block-input")).to_be_focused()  # drawn as a toggle, the cursor inside it
    w.page.keyboard.type("Folded text.")
    w.page.keyboard.press("Escape")
    expect(surface.locator('[data-name="details"]')).to_contain_text("Folded text.")
    text = save(w.page, project)
    assert text.endswith('\n:::details {title="Details"}\nFolded text.\n:::\n')
    assert w.errors == []


@pytest.mark.browser
def test_columns_from_the_menu_are_drawn_and_typed_in(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    surface.get_by_role("button", name="Add a block at the end").click()
    surface.get_by_role("option", name="Columns (2)").click()
    first = surface.locator('[data-name="column"]').first
    expect(first.locator("textarea.block-input")).to_be_focused()
    w.page.keyboard.type("Left.")
    w.page.keyboard.press("Escape")
    text = save(w.page, project)
    assert text.endswith("\n:::columns\n::::column\nLeft.\n::::\n::::column\n::::\n:::\n")
    assert w.errors == []
