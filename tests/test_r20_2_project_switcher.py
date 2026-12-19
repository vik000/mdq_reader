"""R20.2 Project switcher: the project's name heads the Files pane. Its menu lists the recent projects (this one
marked and not clickable), then New project… and Open folder…. A pick shows that project in this window;
Cmd/Ctrl+click opens a new window. In a plain browser the list is shown but cannot switch."""
from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_r1_6_browser import browser, playwright  # noqa: F401  (fixtures)
from test_r9_3_projects import LOOSE, desktop_page  # noqa: F401  (fixture)

REPO = Path(__file__).resolve().parents[1]
WIKI = REPO / "samples" / "06-wiki"
LOOSE_Q = LOOSE.as_posix().replace("/", "%2F")

pytestmark = pytest.mark.browser


def asked_after(page, asked, action) -> list[str]:
    before = len(asked)
    action()
    page.wait_for_timeout(300)
    return asked[before:]


def test_the_name_heads_the_files_pane(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    switcher = w.page.locator("#mdqr-pane-explorer .pane-head #mdqr-root")
    expect(switcher).to_have_text("06-wiki")
    assert switcher.get_attribute("aria-haspopup") == "menu"
    switcher.click()
    menu = w.page.get_by_role("menu", name="Projects")
    expect(menu).to_contain_text("switching works in the desktop app")
    expect(menu.get_by_role("menuitem", name="06-wiki ✓")).to_be_disabled()
    expect(menu.get_by_role("menuitem", name="New project…")).to_have_count(0)  # browser: no desktop actions
    assert switcher.get_attribute("aria-expanded") == "true"
    w.page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(switcher).to_have_attribute("aria-expanded", "false")
    assert w.errors == [] and w.foreign == []


def test_pick_here_or_in_a_new_window(desktop_page):  # noqa: F811
    page, s, asked = desktop_page()
    page.click("[data-view=explorer]")  # the fixture opened the Projects view
    page.click("#mdqr-root")
    menu = page.get_by_role("menu", name="Projects")
    other = menu.get_by_role("menuitem", name="13-loose-documents")
    assert asked_after(page, asked, other.click) == [f"{s.base}/_desktop/open-project?path={LOOSE_Q}"]
    expect(menu).to_have_count(0)
    page.click("#mdqr-root")
    other = page.get_by_role("menu", name="Projects").get_by_role("menuitem", name="13-loose-documents")
    assert asked_after(page, asked, lambda: other.click(modifiers=["ControlOrMeta"])) == [
        f"{s.base}/_desktop/open-project?path={LOOSE_Q}&in=new"]


def test_new_project_and_open_folder_from_the_menu(desktop_page):  # noqa: F811
    page, s, asked = desktop_page()
    page.click("[data-view=explorer]")  # the fixture opened the Projects view
    page.click("#mdqr-root")
    new = page.get_by_role("menu", name="Projects").get_by_role("menuitem", name="New project…")
    assert asked_after(page, asked, new.click) == [f"{s.base}/_desktop/new-project"]
    page.click("#mdqr-root")
    page.keyboard.press("ArrowDown")  # arrows move through the menu
    opener = page.get_by_role("menu", name="Projects").get_by_role("menuitem", name="Open folder…")
    assert asked_after(page, asked, opener.click) == [f"{s.base}/_desktop/open-folder"]
