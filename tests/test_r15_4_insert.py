"""R15.4 Insert. A + beside each block (and "+ Add a block" at the end) opens a menu of Markdown and MDQ blocks; "/"
typed alone in a text box opens the same menu, filtered by the word after it. The new block is a text box with its
Markdown ready to type in; a plain Text block is added to the file only once it has text."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nFirst paragraph.\n\nLast.\n"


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
def test_plus_inserts_a_heading_below_a_block(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    block = surface.locator("[data-mdq-block]", has_text="First paragraph")
    block.hover()
    block.get_by_role("button", name="Insert a block below").click()
    menu = surface.get_by_role("listbox", name="Insert a block")
    expect(menu).to_be_visible()
    menu.get_by_role("option", name="Heading 2").click()
    box = surface.locator("textarea.block-input")
    expect(box).to_be_focused()
    expect(box).to_have_value("## ")
    p.keyboard.type("Middle")
    p.keyboard.press("Escape")
    expect(surface.locator("h2")).to_have_text("Middle")
    assert save(p, project) == "# Notes\n\nFirst paragraph.\n\n## Middle\n\nLast.\n"
    assert w.errors == []


@pytest.mark.browser
def test_slash_in_an_empty_block_picks_by_keyboard(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.get_by_role("button", name="Add a block at the end").click()
    surface.get_by_role("option", name="Text").click()
    box = surface.locator("textarea.block-input")
    expect(box).to_be_focused()
    p.keyboard.type("/tab")
    menu = surface.get_by_role("listbox", name="Insert a block")
    expect(menu.get_by_role("option")).to_have_count(1)
    p.keyboard.press("Enter")
    expect(box).to_have_value("| Column | Column |\n| --- | --- |\n|  |  |")
    p.keyboard.type("x")  # the cursor waits in the first cell
    p.keyboard.press("Escape")
    expect(surface.locator("table td").first).to_have_text("x")
    assert save(p, project).endswith("Last.\n\n| Column | Column |\n| --- | --- |\n| x |  |\n")
    assert w.errors == []


@pytest.mark.browser
def test_an_untyped_new_block_adds_nothing(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.get_by_role("button", name="Add a block at the end").click()
    p.keyboard.press("Enter")  # the first option: Text
    expect(surface.locator("textarea.block-input")).to_be_focused()
    p.keyboard.press("Escape")
    expect(surface.locator("textarea")).to_have_count(0)
    expect(p.locator("#mdqr-edit")).to_have_class("edit")  # nothing changed
    assert w.errors == []


@pytest.mark.browser
def test_a_container_from_the_menu_becomes_a_frame(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    block = surface.locator("[data-mdq-block]", has_text="Notes").first
    block.hover()
    block.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Details").click()
    # R17.8 (edited on purpose): wait for the new text box; keys typed before it opens are lost (Victor's Mac)
    expect(surface.locator(".kind-container textarea.block-input")).to_be_focused()
    p.keyboard.type("Hidden text")
    p.keyboard.press("Escape")
    frame = surface.locator(".kind-container")
    expect(frame.locator(".container-label")).to_contain_text(":::details")
    expect(frame.locator(".container-body")).to_contain_text("Hidden text")
    text = save(p, project)
    assert text.startswith('# Notes\n\n:::details {title="Details"}\nHidden text\n:::\n\nFirst paragraph.')
    assert w.errors == []


@pytest.mark.browser
def test_an_empty_document_gets_its_first_block(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "empty.md").write_text("")
    w = open_page(serve(project, "empty.md"))
    p = w.page
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    expect(surface.locator(".blocks-empty")).to_be_visible()
    surface.get_by_role("button", name="Add a block at the end").click()
    surface.get_by_role("option", name="Heading 1").click()
    p.keyboard.type("Start")
    p.keyboard.press("Escape")
    expect(surface.locator("h1")).to_have_text("Start")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "empty.md").read_text() == "# Start\n"
    assert w.errors == []
