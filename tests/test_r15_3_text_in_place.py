"""R15.3 Text in place. On the block surface, Enter, a double click or a click on the selected block types in it:
the block shows its own Markdown in a text box with a format toolbar; Cmd+B/I/E/K format; Enter continues a list or a
quote. Every keystroke goes to the source editor (unsaved marker, drafts, Cmd+S, live preview). Esc, Cmd+Enter or a
click elsewhere shows the block rendered again; an emptied block is removed."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nFirst paragraph.\n\n- one\n- two\n\nLast.\n"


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
    return (project / "index.md").read_text()


@pytest.mark.browser
def test_enter_types_in_a_block_and_esc_renders_it(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").click()
    p.keyboard.press("Enter")
    box = surface.locator("textarea.block-input")
    expect(box).to_be_focused()
    expect(box).to_have_value("First paragraph.")
    p.keyboard.type(" More **bold**.")
    expect(p.locator("#mdqr-edit")).to_have_class("edit dirty")
    p.keyboard.press("Escape")
    expect(box).to_have_count(0)
    expect(surface.locator("strong", has_text="bold")).to_be_visible()
    assert save(p, project) == DOC.replace("First paragraph.", "First paragraph. More **bold**.")
    assert w.errors == []


@pytest.mark.browser
def test_double_click_and_the_toolbar(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="Last.").dblclick()
    box = surface.locator("textarea.block-input")
    expect(box).to_be_focused()
    p.keyboard.press("ControlOrMeta+a")
    surface.get_by_role("button", name="Heading 2").click()
    expect(box).to_have_value("## Last.")
    expect(box).to_be_focused()  # the toolbar keeps the focus in the text box
    p.keyboard.press("ControlOrMeta+Enter")
    expect(surface.locator("h2")).to_have_text("Last.")
    assert save(p, project).endswith("\n## Last.\n")
    assert w.errors == []


@pytest.mark.browser
def test_format_shortcuts(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").dblclick()
    box = surface.locator("textarea.block-input")
    p.keyboard.type(" ")
    p.keyboard.press("ControlOrMeta+b")
    p.keyboard.type("strong")
    expect(box).to_have_value("First paragraph. **strong**")
    # R15.9 (edited on purpose): End does not move the caret in WebKit on a Mac, so put it at the end directly
    box.evaluate("t => t.setSelectionRange(t.value.length, t.value.length)")
    p.keyboard.type(" ")
    p.keyboard.press("ControlOrMeta+k")
    # R15.7 (edited on purpose): Cmd+K opens the link menu; its first choice is the web address
    expect(surface.get_by_role("option", name="Web address…")).to_be_visible()
    p.keyboard.press("Enter")
    p.keyboard.type("https://example.com")
    expect(box).to_have_value("First paragraph. **strong** [link](https://example.com)")
    p.keyboard.press("Escape")
    expect(surface.locator("a", has_text="link")).to_be_visible()
    assert w.errors == []


@pytest.mark.browser
def test_enter_continues_a_list_and_ends_it(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="two").dblclick()
    box = surface.locator("textarea.block-input")
    expect(box).to_have_value("- two")
    p.keyboard.press("Enter")
    p.keyboard.type("three")
    expect(box).to_have_value("- two\n- three")
    p.keyboard.press("Enter")
    p.keyboard.press("Enter")  # an empty item: the list ends
    expect(box).to_have_value("- two\n- three\n")
    p.keyboard.press("Escape")
    expect(surface.locator("li", has_text="three")).to_be_visible()
    assert "- one\n- two\n- three\n" in save(p, project)
    assert w.errors == []


@pytest.mark.browser
def test_an_emptied_block_is_removed_and_the_preview_follows(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    p.locator("#mdqr-split").click()
    surface.locator("[data-mdq-block]", has_text="First paragraph").dblclick()
    p.keyboard.press("ControlOrMeta+a")
    p.keyboard.type("Changed")
    expect(p.locator("#mdqr-document")).to_contain_text("Changed")  # live, while typing
    p.keyboard.press("ControlOrMeta+a")
    p.keyboard.press("Backspace")
    surface.locator("[data-mdq-block]", has_text="Last.").click()  # a click elsewhere closes it
    expect(surface.locator("textarea")).to_have_count(0)
    assert save(p, project) == "# Notes\n\n- one\n- two\n\nLast.\n"
    assert w.errors == []


@pytest.mark.browser
def test_undo_after_typing_in_a_block(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="Last.").dblclick()
    p.keyboard.type(" Typed")
    p.keyboard.press("Escape")
    expect(surface).to_contain_text("Last. Typed")
    p.keyboard.press("ControlOrMeta+z")
    expect(surface).not_to_contain_text("Typed")
    assert w.errors == []
