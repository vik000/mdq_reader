"""R15.2 Block edits and undo. A block on the surface is selected by a click (or Up/Down); Delete removes it and
Cmd+D duplicates it. Every block edit is one change in the source editor, so Cmd+Z undoes it (in the same history
as typing in Source), the unsaved marker, drafts, Cmd+S and versions work as for typing, and the live preview
follows."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "src" / "mdq_reader" / "static"

DOC = "# Notes\n\nFirst paragraph.\n\nSecond paragraph.\n\n- one\n- two\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def test_block_edits_go_through_the_editor_only():
    blocks = (STATIC / "blocks.js").read_text()
    assert "replaceLines" in blocks and "fetch(" not in blocks
    bundle = (REPO / "editor-src" / "editor.js").read_text()
    assert "isolateHistory" in bundle  # one undo step per block edit
    vendor = json.loads((STATIC / "vendor" / "VENDOR.json").read_text())
    assert "codemirror/editor.js" in vendor["files"]


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def editor_text(p):
    return p.evaluate("document.querySelector('#mdqr-editor').shadowRoot.querySelector('.cm-content').innerText")


@pytest.mark.browser
def test_click_selects_and_arrows_move(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").click()
    selected = surface.locator("[data-mdq-block].selected")
    expect(selected).to_have_count(1)
    expect(selected).to_contain_text("First paragraph")
    p.keyboard.press("ArrowDown")
    expect(selected).to_contain_text("Second paragraph")
    p.keyboard.press("ArrowUp")
    p.keyboard.press("ArrowUp")
    expect(selected.locator("h1")).to_have_text("Notes")
    p.keyboard.press("Escape")
    expect(selected).to_have_count(0)
    assert w.errors == []


@pytest.mark.browser
def test_delete_then_undo_and_redo(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").click()
    p.keyboard.press("Delete")
    expect(surface).not_to_contain_text("First paragraph")
    expect(surface.locator("[data-mdq-block].selected")).to_contain_text("Second paragraph")  # the next one
    expect(p.locator("#mdqr-edit")).to_have_class("edit dirty")  # unsaved, like typing
    assert (project / "index.md").read_text() == DOC  # nothing written
    p.keyboard.press("ControlOrMeta+z")
    expect(surface).to_contain_text("First paragraph")
    p.keyboard.press("ControlOrMeta+Shift+z")
    expect(surface).not_to_contain_text("First paragraph")
    # one blank line between the blocks that are left
    p.get_by_role("button", name="Source").click()
    assert "# Notes\n\nSecond paragraph." in editor_text(p).replace("\n\n\n", "\n\n")
    assert w.errors == []


@pytest.mark.browser
def test_duplicate_and_save_as_a_version(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="Second paragraph").click()
    p.keyboard.press("ControlOrMeta+d")
    expect(surface.locator("[data-mdq-block]", has_text="Second paragraph")).to_have_count(2)
    item = surface.locator("[data-mdq-block]", has_text="one").last
    item.click()
    p.keyboard.press("ControlOrMeta+d")  # a list item: copied right under it (the list stays tight)
    expect(surface.locator("li", has_text="one")).to_have_count(2)
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "index.md").read_text() == (
        "# Notes\n\nFirst paragraph.\n\nSecond paragraph.\n\nSecond paragraph.\n\n- one\n- one\n- two\n")
    assert w.errors == []


@pytest.mark.browser
def test_the_split_preview_follows_block_edits(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    p.locator("#mdqr-split").click()
    expect(p.locator("#mdqr-document")).to_contain_text("First paragraph")
    surface.locator("[data-mdq-block]", has_text="First paragraph").click()
    p.keyboard.press("Backspace")
    expect(p.locator("#mdqr-document")).not_to_contain_text("First paragraph")
    assert w.errors == []


@pytest.mark.browser
def test_undo_is_shared_with_typing_in_source(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").click()
    p.keyboard.press("Delete")
    p.get_by_role("button", name="Source").click()
    cm = p.locator("#mdqr-editor .cm-content")
    expect(cm).not_to_contain_text("First paragraph")
    cm.click()
    p.keyboard.press("ControlOrMeta+z")  # the block edit, undone in the editor
    expect(cm).to_contain_text("First paragraph")
    assert w.errors == []


@pytest.mark.browser
def test_a_read_only_file_is_not_changed(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "mixed.md").write_bytes(b"# Mixed\r\n\nA line.\n")  # mixed line endings: read-only
    w = open_page(serve(project, "mixed.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Mixed")
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    surface.locator("[data-mdq-block]", has_text="A line").click()
    p.keyboard.press("Delete")
    expect(p.locator("#mdqr-status")).to_contain_text("read-only")
    expect(surface).to_contain_text("A line.")
    assert w.errors == []
