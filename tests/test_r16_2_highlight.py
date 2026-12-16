"""R16.2 Highlight. In a block's text box, the toolbar's == button (and Cmd+Shift+H) wraps the selection in
`==...==`, and takes the highlight away when pressed again. A selection that starts or ends inside a link or a code
span is refused with a message. Typing `==text==` highlights too (it is MDQ's own syntax)."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nSome plain text with `code here` and [a link](https://example.org) in it.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def toggle(p, text, a, b):
    return p.evaluate("([t, a, b]) => import('/static/layout.js').then((m) => m.toggleHighlight(t, a, b))", [text, a, b])


@pytest.mark.browser
def test_on_then_off_gives_back_the_same_text(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    text = "Some plain text."
    on = toggle(p, text, 5, 10)
    assert on == {"text": "Some ==plain== text.", "a": 7, "b": 12}
    off = toggle(p, on["text"], on["a"], on["b"])
    assert off == {"text": text, "a": 5, "b": 10}
    # the marks selected with the text come off too
    assert toggle(p, "Some ==plain== text.", 5, 14)["text"] == text


@pytest.mark.browser
def test_a_selection_across_a_link_or_code_is_refused(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    text = DOC.splitlines()[2]
    code = text.index("`code")
    link = text.index("[a link]")
    assert "error" in toggle(p, text, code + 2, code + 20)  # starts inside the code span
    assert "error" in toggle(p, text, link - 4, link + 4)  # ends inside the link
    assert "error" in toggle(p, text, code + 1, code + 5)  # inside the code span
    whole = toggle(p, text, link, text.index(")", link) + 1)  # all of the link is fine
    assert whole["text"].count("==[a link](https://example.org)==") == 1
    assert "error" in toggle(p, "[[notes/a.md]] after", 3, 18)
    assert "error" in toggle(p, "one\ntwo", 1, 6)  # one line only


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


@pytest.mark.browser
def test_highlight_in_the_text_box(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="Some plain").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(5, 10)")  # "plain"
    surface.get_by_role("button", name="Highlight (Cmd+Shift+H)").click()
    expect(box).to_have_value(DOC.splitlines()[2].replace("plain", "==plain=="))
    box.press("ControlOrMeta+Shift+h")  # off again
    expect(box).to_have_value(DOC.splitlines()[2])
    box.press("ControlOrMeta+Shift+h")
    box.press("Escape")
    expect(surface.locator("mark")).to_have_text("plain")
    # refused: the status bar says why and the text stays
    expect(surface.locator("[data-mdq-block].selected")).to_contain_text("Some")  # still selected after Esc
    p.keyboard.press("Enter")  # types in the selected block
    box = surface.locator("textarea.block-input")
    start = DOC.splitlines()[2].replace("plain", "==plain==").index("`code") + 2
    box.evaluate(f"(t) => t.setSelectionRange({start}, {start + 20})")
    box.press("ControlOrMeta+Shift+h")
    expect(p.locator("#mdqr-status")).to_contain_text("cannot start or end inside a link or a code span")
    expect(box).to_have_value(DOC.splitlines()[2].replace("plain", "==plain=="))
    box.press("Escape")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "index.md").read_text() == DOC.replace("plain", "==plain==")
    assert w.errors == []
