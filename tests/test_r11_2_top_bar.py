"""R11.2 Top bar: one view switcher that loops Rendered -> Plain -> Source (as in Obsidian; P and S still jump),
Calc as a switch, Reload and the right pane as small icons, and no Settings button (the activity bar's gear is the
only one)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

REPO = Path(__file__).resolve().parents[1]
RICH = REPO / "samples" / "07-rich"
STATIC = REPO / "src" / "mdq_reader" / "static"


def test_the_bar_holds_only_the_new_controls():
    html = (STATIC / "index.html").read_text()
    bar = html[html.index('<header class="bar">'): html.index("</header>")]
    ids = re.findall(r'<button id="([^"]+)"', bar)
    assert ids == ["mdqr-view", "mdqr-calc", "mdqr-reload", "mdqr-data-toggle"]
    assert "Settings" not in bar
    for icon in ("mdqr-reload", "mdqr-data-toggle"):  # icons need a name for screen readers
        assert re.search(rf'id="{icon}" class="icon" type="button"[^>]* aria-label="[^"]+"', bar)


@pytest.mark.browser
def test_the_switcher_loops_through_the_views(serve, open_page):
    w = open_page(serve(RICH, "index.mdq"))
    p = w.page
    view, label = p.locator("#mdqr-view"), p.locator("#mdqr-view-label")
    expect(view).to_have_attribute("data-view", "rendered")
    expect(label).to_have_text("Rendered")
    expect(p.locator("img.mdq-diagram").first).to_be_visible()

    view.click()
    expect(view).to_have_attribute("data-view", "plain")
    expect(label).to_have_text("Plain")
    expect(p.locator("#mdqr-document pre.mdq-mermaid")).to_have_count(0)  # fallbacks: no diagram source as figure
    expect(p.locator("#mdqr-document img.mdq-diagram")).to_have_count(0)

    view.click()
    expect(view).to_have_attribute("data-view", "source")
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-source-text")).to_contain_text("[!NOTE]")

    view.click()  # R13.1: then Edit, the source beside the rendered preview
    expect(view).to_have_attribute("data-view", "edit")
    expect(p.locator("#mdqr-edit")).to_be_visible()
    expect(p.locator("img.mdq-diagram").first).to_be_visible()

    view.click()  # back to the start: rendered, not plain
    expect(view).to_have_attribute("data-view", "rendered")
    expect(p.locator("#mdqr-edit")).to_be_hidden()
    expect(p.locator("#mdqr-source")).to_be_hidden()
    expect(p.locator("img.mdq-diagram").first).to_be_visible()

    p.keyboard.press("s")  # keys jump straight to a view
    expect(view).to_have_attribute("data-view", "source")
    p.keyboard.press("Escape")
    expect(view).to_have_attribute("data-view", "rendered")
    assert w.errors == []


@pytest.mark.browser
def test_calc_switch_reload_and_pane_icons(serve, open_page):
    w = open_page(serve(REPO / "samples" / "08-calc", "solar.mdq"))
    p = w.page
    calc = p.get_by_role("button", name="Calc")
    expect(calc).to_have_attribute("aria-pressed", "false")
    calc.click()
    expect(calc).to_have_attribute("aria-pressed", "true")
    pane = p.get_by_role("button", name="Outline and data pane")
    expect(pane).to_have_attribute("aria-pressed", "true")
    pane.click()
    expect(p.locator("#mdqr-right")).to_be_hidden()
    p.get_by_role("button", name="Reload").click()
    expect(p.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    p.click("#mdqr-activity-settings")
    expect(p.locator("#mdqr-settings")).to_be_visible()
    expect(p.locator("#mdqr-activity-settings")).to_have_attribute("aria-pressed", "true")
    p.keyboard.press("Escape")
    expect(p.locator("#mdqr-activity-settings")).to_have_attribute("aria-pressed", "false")
    assert w.errors == []
