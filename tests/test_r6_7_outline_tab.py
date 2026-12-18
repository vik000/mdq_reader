"""R6.7 The Outline tab can always be clicked. Victor (2026-12-17): on a new page the Outline tab was greyed out, with
no reason given. It turned on only once a page had two headings. Now the tab is enabled for every document; a page
with no headings says how to get some. A short outline (fewer than two headings) is still not opened by itself: the
pane opens on another tab, or stays closed, unless the user picked Outline for this document."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect


@pytest.mark.browser
def test_the_outline_tab_is_enabled_on_a_page_without_headings(serve, open_page, tmp_path):
    (tmp_path / "new.md").write_text("Just a line.\n")
    w = open_page(serve(tmp_path, "new.md"))
    p = w.page
    expect(p.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    expect(p.locator("#mdqr-right")).to_be_hidden()  # still closed by itself (R18.6)
    p.get_by_role("button", name="Outline and data pane").click()  # opens Properties
    tab = p.locator("#mdqr-tab-outline")
    expect(tab).to_be_enabled()
    tab.click()
    expect(p.locator("#mdqr-outline")).to_be_visible()
    expect(p.locator("#mdqr-outline-empty")).to_be_visible()
    expect(p.locator("#mdqr-outline-empty")).to_contain_text("No headings yet")
    expect(tab).to_have_attribute("aria-selected", "true")
    assert w.errors == []


@pytest.mark.browser
def test_one_heading_is_listed_once_picked(serve, open_page, tmp_path):
    (tmp_path / "one.md").write_text("# Only title\n\nText.\n")
    (tmp_path / "two.md").write_text("# First\n\n## Second\n")
    w = open_page(serve(tmp_path, "one.md"))
    p = w.page
    expect(p.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    p.get_by_role("button", name="Outline and data pane").click()
    p.locator("#mdqr-tab-outline").click()
    expect(p.locator("#mdqr-outline a")).to_have_text(["Only title"])
    expect(p.locator("#mdqr-outline-empty")).to_be_hidden()
    p.locator("#mdqr-tree .file", has_text="two.md").click()  # a longer outline follows the document
    expect(p.locator("#mdqr-outline a")).to_have_text(["First", "Second"])
    assert w.errors == []


@pytest.mark.browser
def test_a_short_outline_does_not_open_by_itself(serve, open_page, tmp_path):
    (tmp_path / "a.md").write_text("# A\n\n## A2\n")
    (tmp_path / "b.md").write_text("# B only\n")
    w = open_page(serve(tmp_path, "a.md"))
    p = w.page
    p.evaluate("localStorage.setItem('mdq-reader-right-tab', 'outline')")
    p.reload()
    expect(p.locator("#mdqr-outline")).to_be_visible()  # two headings: opens as before
    p.locator("#mdqr-tree .file", has_text="b.md").click()
    expect(p.locator("#mdqr-path")).to_have_text(re.compile(r"b\.md$"))
    expect(p.locator("#mdqr-right")).to_be_hidden()  # one heading, not picked here: the pane closes, as before
    expect(p.locator("#mdqr-tab-outline")).to_be_enabled()
    assert w.errors == []
