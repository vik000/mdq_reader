"""R9.1 Activity bar: big icon buttons on the far left switch the side pane (Explorer, Projects), like VS Code;
the gear opens Settings; clicking the shown view (or `b`) hides the pane; the choice survives a reload."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "src" / "mdq_reader" / "static"
WIKI = REPO / "samples" / "06-wiki"

pytestmark = pytest.mark.browser


def pressed(page, selector: str) -> str:
    return page.locator(selector).get_attribute("aria-pressed")


def test_buttons_have_icons_and_names(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    buttons = w.page.locator("#mdqr-activity button")
    assert buttons.count() == 3  # R13.6: + Files; R20.4: Files became the Files pane's + menu
    for i in range(3):
        assert buttons.nth(i).locator("svg").count() == 1
    assert [buttons.nth(i).inner_text().strip() for i in range(3)] == ["Projects", "Files", "Settings"]  # R11.3: Projects first; R20.1: Explorer is now "Files"
    assert pressed(w.page, "[data-view=explorer]") == "true"
    assert w.page.is_visible("#mdqr-tree") and w.page.is_hidden("#mdqr-pane-projects")
    assert w.errors == [] and w.foreign == []


def test_switching_views(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    w.page.click("[data-view=projects]")
    assert w.page.is_visible("#mdqr-pane-projects") and w.page.is_hidden("#mdqr-pane-explorer")
    assert pressed(w.page, "[data-view=projects]") == "true" and pressed(w.page, "[data-view=explorer]") == "false"
    w.page.click("[data-view=explorer]")
    assert w.page.is_visible("#mdqr-tree")


def test_clicking_the_shown_view_hides_the_pane(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    w.page.click("[data-view=explorer]")
    assert w.page.is_hidden("#mdqr-sidebar") and pressed(w.page, "[data-view=explorer]") == "false"
    w.page.click("[data-view=explorer]")
    assert w.page.is_visible("#mdqr-sidebar")


def test_b_toggles_the_pane(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    w.page.keyboard.press("b")
    assert w.page.is_hidden("#mdqr-sidebar")
    w.page.keyboard.press("b")
    assert w.page.is_visible("#mdqr-sidebar") and w.page.is_visible("#mdqr-tree")


def test_the_choice_survives_a_reload(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    w.page.click("[data-view=projects]")
    w.page.reload()
    expect(w.page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    assert w.page.is_visible("#mdqr-pane-projects") and pressed(w.page, "[data-view=projects]") == "true"


def test_a_damaged_stored_choice_is_ignored(serve, open_page):
    s = serve(WIKI, "index.mdq")
    w = open_page(s)
    w.page.evaluate("localStorage.setItem('mdq-reader-view', '{oops')")
    w.page.reload()
    expect(w.page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    assert w.page.is_visible("#mdqr-tree") and w.errors == []


def test_the_gear_opens_settings_and_follows_it(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    w.page.click("#mdqr-activity-settings")
    expect(w.page.locator("#mdqr-settings")).to_be_visible()
    assert pressed(w.page, "#mdqr-activity-settings") == "true"
    w.page.click("#mdqr-settings-close")
    expect(w.page.locator("#mdqr-activity-settings")).to_have_attribute("aria-pressed", "false")


def test_the_activity_bar_is_plain_web_code():
    text = (STATIC / "activity.js").read_text()
    assert "__TAURI" not in text and "fetch(" not in text and "innerHTML" not in text
