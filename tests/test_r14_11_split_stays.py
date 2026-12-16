"""R14.11 The split stays on across views. Victor (2026-12-16, Mac): "when I click on source, the split pane
disappears": picking Rendered ended the split, so Source came back without it. Now only the split button (2) turns
it off; a rendered view is shown alone until the block editor (R15) can edit it on the left."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nSome *text*.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


@pytest.mark.browser
def test_the_split_comes_back_with_source(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    split = p.locator("#mdqr-split")
    split.click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    p.get_by_role("button", name="Rendered").click()
    expect(p.locator("#mdqr-source")).to_be_hidden()
    expect(split).to_have_attribute("aria-pressed", "true")  # still on
    p.get_by_role("button", name="Source").click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")  # beside it again

    p.locator("#mdqr-lock").click()  # and while editing
    expect(p.locator("#mdqr-editor .cm-content")).to_be_visible()
    expect(p.locator("#mdqr-document h1")).to_be_visible()
    p.get_by_role("button", name="Rendered").click()
    p.get_by_role("button", name="Source").click()
    # R15.1 (edited on purpose): a rendered view no longer closes the editor (it shows the blocks), so the
    # editor is back without unlocking again
    expect(p.locator("#mdqr-editor .cm-content")).to_be_visible()
    expect(p.locator("#mdqr-document h1")).to_be_visible()

    p.locator("#mdqr-editor .cm-content").click()
    p.keyboard.press("Escape")
    split.click()  # only the button turns it off
    expect(split).to_have_attribute("aria-pressed", "false")
    expect(p.locator("#mdqr-document")).to_be_hidden()
    assert w.errors == []
