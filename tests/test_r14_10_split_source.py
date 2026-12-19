"""R14.10 Split from Source: the view switch names the main (left) pane and the split adds the rendered page beside
it. Victor (2026-12-16): Source did not allow the split pane (the switch then named the right side and Source turned
the split off)."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nSome *text*.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


@pytest.mark.browser
def test_source_then_split_shows_both(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.get_by_role("button", name="Source", exact=True).click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    p.locator("#mdqr-split").click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "source")  # Source stays picked
    expect(p.locator("#mdqr-split")).to_have_attribute("aria-pressed", "true")

    p.get_by_role("button", name="Source", exact=True).click()  # picking Source again keeps the split
    expect(p.locator("#mdqr-document h1")).to_be_visible()
    expect(p.locator("#mdqr-split")).to_have_attribute("aria-pressed", "true")
    assert w.errors == []


@pytest.mark.browser
def test_editing_source_then_split(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.get_by_role("button", name="Source", exact=True).click()
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-editor .cm-content")).to_be_visible()
    expect(p.locator("#mdqr-document")).to_be_hidden()
    p.locator("#mdqr-split").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "source")
    p.locator("#mdqr-split").click()
    expect(p.locator("#mdqr-document")).to_be_hidden()
    expect(p.locator("#mdqr-editor .cm-content")).to_be_visible()
    assert w.errors == []
