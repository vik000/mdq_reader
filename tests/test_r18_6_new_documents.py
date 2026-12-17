"""R18.6 Properties for a new document. Victor (testing R18): a new document had no way to add metadata. It has no
outline and no data, so the right pane stayed closed, and the editor had the focus, so the I key typed an "i". The
pane button (D) now opens the Properties tab when the document has no other tab: properties, sources and, through
"Edit as YAML…", any other front matter (variables included) can be added to a document that has none."""
from __future__ import annotations

import pytest


@pytest.mark.browser
def test_a_new_document_gets_its_front_matter_from_the_pane_button(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    (tmp_path / "new.md").write_text("# Untitled\n")
    w = open_page(serve(tmp_path, "new.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Untitled")
    expect(p.locator("#mdqr-right")).to_be_hidden()  # nothing to show yet: the pane is closed
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    p.get_by_role("button", name="Outline and data pane").click()
    panel = p.locator("#mdqr-properties")
    expect(panel).to_be_visible()
    expect(p.locator("#mdqr-tab-properties")).to_have_attribute("aria-selected", "true")
    title = panel.locator("input[name=title]")
    expect(title).not_to_have_attribute("readonly", "")
    title.fill("My note")
    title.press("Enter")
    expect(p.locator("#mdqr-status")).to_contain_text("Title changed")
    panel.get_by_role("button", name="Edit as YAML…").click()
    side = p.get_by_role("dialog", name="Side editor")
    side.get_by_role("textbox", name="Source").fill("title: My note\nvariables:\n  rooms:\n    type: number")
    side.get_by_role("button", name="Done").click()
    expect(side).to_be_hidden()
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (tmp_path / "new.md").read_text() == "---\ntitle: My note\nvariables:\n  rooms:\n    type: number\n---\n# Untitled\n"
    # rooms has no source: the page now asks for it under Data > Inputs (R4)
    expect(p.locator("#mdqr-data")).to_contain_text("rooms")
    assert w.errors == []
