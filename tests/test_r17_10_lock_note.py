"""R17.10 Locking with unsaved edits shows the file again and says the edits were kept. The note was replaced by
"Rendered <time>" when the file's render came back, so on Victor's Mac a new highlight seemed to vanish on lock."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nSome plain text here.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


@pytest.mark.browser
def test_the_note_outlives_the_render(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    surface.locator(".kind-paragraph").click()
    p.keyboard.press("Enter")
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(5, 10)")
    box.press("ControlOrMeta+Shift+h")
    box.press("Escape")
    expect(surface.locator("mark")).to_have_text("plain")
    p.locator("#mdqr-lock").click()  # locked without saving: the file is shown, the edits are kept as a draft
    expect(p.locator("#mdqr-document p")).to_have_text("Some plain text here.")
    p.wait_for_timeout(800)  # the file's render has come back
    expect(p.locator("#mdqr-status")).to_have_text("Unsaved edits kept: unlock (E) to get them back")
    assert (project / "index.md").read_text() == DOC
    p.locator("#mdqr-lock").click()  # unlock: the kept edits are offered back
    p.locator("#mdqr-edit-banner").get_by_role("button", name="Restore").click()
    expect(surface.locator("mark")).to_have_text("plain")
    assert w.errors == []
