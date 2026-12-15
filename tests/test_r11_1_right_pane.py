"""R11.1 Right pane: the page's outline and its data are two tabs of one pane on the right (as in Obsidian), shown
or hidden as a whole with D (or the button). The tab last picked is remembered; a document that waits for values
opens on Data. The left side pane keeps only the project's files."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
WIKI = SAMPLES / "06-wiki"
STATIC = REPO / "src" / "mdq_reader" / "static"


def test_the_outline_left_the_left_pane():
    html = (STATIC / "index.html").read_text()
    left = html[html.index('id="mdqr-sidebar"'): html.index('class="content"')]
    right = html[html.index('id="mdqr-right"'):]
    assert "mdqr-outline" not in left
    assert 'id="mdqr-outline"' in right and 'id="mdqr-data"' in right
    assert right.index('id="mdqr-tab-outline"') < right.index('id="mdqr-tab-data"')


def tabs(page) -> dict[str, str | None]:
    return {t: page.locator(f"#mdqr-tab-{t}").get_attribute("aria-selected") for t in ("outline", "data")}


@pytest.mark.browser
def test_two_tabs_one_pane(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    p = w.page
    pane, outline, data = p.locator("#mdqr-right"), p.locator("#mdqr-outline"), p.locator("#mdqr-data")
    expect(pane).to_be_visible()
    expect(data).to_be_visible()  # Data first, as before R11
    expect(outline).to_be_hidden()
    assert tabs(p) == {"outline": "false", "data": "true"}

    p.click("#mdqr-tab-outline")
    expect(outline).to_be_visible()
    expect(data).to_be_hidden()
    expect(outline.locator("a").first).to_be_visible()
    assert tabs(p) == {"outline": "true", "data": "false"}

    p.keyboard.press("d")  # the whole pane
    expect(pane).to_be_hidden()
    expect(p.locator("#mdqr-data-toggle")).to_have_attribute("aria-pressed", "false")
    p.keyboard.press("d")
    expect(outline).to_be_visible()  # back on the same tab

    p.reload()  # the picked tab is remembered
    expect(p.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    expect(outline).to_be_visible()
    assert w.errors == []


@pytest.mark.browser
def test_the_outline_follows_the_document(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    p = w.page
    p.click("#mdqr-tab-outline")
    first = p.locator("#mdqr-outline a").first.text_content()
    p.locator("#mdqr-tree .file", has_text="setup.md").click()
    expect(p.locator("#mdqr-path")).to_have_text(re.compile(r"setup\.md$"))
    expect(p.locator("#mdqr-outline a").first).not_to_have_text(first)


@pytest.mark.browser
def test_a_document_waiting_for_values_opens_data(serve, open_page):
    w = open_page(serve(SAMPLES / "08-calc", "solar.mdq"))
    p = w.page
    p.evaluate("localStorage.setItem('mdq-reader-right-tab', 'outline')")  # the user prefers Outline
    p.reload()
    expect(p.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    expect(p.locator("#mdqr-data").get_by_label("client")).to_be_visible()  # the values are asked for there
    assert tabs(p)["data"] == "true"
    assert p.evaluate("localStorage.getItem('mdq-reader-right-tab')") == "outline"  # the preference stays
