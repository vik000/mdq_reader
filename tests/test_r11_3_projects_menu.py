"""R11.3 Projects first, like an Open menu: New project… and Open folder… at the top, then the recent projects. In
the desktop app a click shows the project in THIS window; Cmd/Ctrl+click, a middle click or the right-click menu's
"Open in new window" opens a new one. The shell makes new project folders (never over an existing one)."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_r1_6_browser import browser, playwright  # noqa: F401  (fixtures)
from test_r7_3_shell import TAURI, find_app
from test_r9_3_projects import LOOSE, desktop_page  # noqa: F401  (fixture)

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "src" / "mdq_reader" / "static"
LOOSE_Q = LOOSE.as_posix().replace("/", "%2F")


def test_projects_come_first_in_the_activity_bar():
    html = (STATIC / "index.html").read_text()
    bar = html[html.index('id="mdqr-activity"'): html.index("</nav>", html.index('id="mdqr-activity"'))]
    assert re.findall(r'data-view="(\w+)"', bar) == ["projects", "explorer"]  # R13.6: + Files; R20.4: Files became the + menu
    pane = html[html.index('id="mdqr-pane-projects"'):]
    assert pane.index("mdqr-new-project") < pane.index("mdqr-open-folder") < pane.index('id="mdqr-projects"')


def asked_after(page, asked, action) -> list[str]:
    before = len(asked)
    action()
    page.wait_for_timeout(300)
    return asked[before:]


@pytest.mark.browser
def test_a_click_asks_for_this_window_and_cmd_click_for_a_new_one(desktop_page):  # noqa: F811
    page, s, asked = desktop_page()
    project = page.locator("#mdqr-projects .project", has_text="13-loose-documents")
    assert asked_after(page, asked, project.click) == [f"{s.base}/_desktop/open-project?path={LOOSE_Q}"]
    assert asked_after(page, asked, lambda: project.click(modifiers=["ControlOrMeta"])) == [
        f"{s.base}/_desktop/open-project?path={LOOSE_Q}&in=new"]
    assert asked_after(page, asked, lambda: project.click(button="middle")) == [
        f"{s.base}/_desktop/open-project?path={LOOSE_Q}&in=new"]
    expect(page.locator("#mdqr-document h1")).to_have_text("Lighthouse wiki")  # the page stayed


@pytest.mark.browser
def test_the_right_click_menu(desktop_page):  # noqa: F811
    page, s, asked = desktop_page()
    project = page.locator("#mdqr-projects .project", has_text="13-loose-documents")
    project.click(button="right")
    menu = page.get_by_role("menu")
    expect(menu.get_by_role("menuitem")).to_have_text(["Open", "Open in new window"])
    assert asked_after(page, asked, lambda: menu.get_by_role("menuitem", name="Open in new window").click()) == [
        f"{s.base}/_desktop/open-project?path={LOOSE_Q}&in=new"]
    expect(menu).to_have_count(0)  # closed after the choice
    project.click(button="right")
    expect(page.get_by_role("menu")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)
    # the current project and missing ones have no menu
    page.locator("#mdqr-projects .current .project").click(button="right", force=True)
    expect(page.get_by_role("menu")).to_have_count(0)


@pytest.mark.browser
def test_new_project_and_open_folder(desktop_page):  # noqa: F811
    page, s, asked = desktop_page()
    expect(page.locator("#mdqr-project-actions")).to_be_visible()
    assert asked_after(page, asked, lambda: page.click("#mdqr-new-project")) == [f"{s.base}/_desktop/new-project"]
    assert asked_after(page, asked, lambda: page.click("#mdqr-open-folder")) == [f"{s.base}/_desktop/open-folder"]


# --- the shell ---------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def app() -> Path:
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


def make(app: Path, folder: Path) -> dict:
    out = subprocess.run([str(app), "--new-project-check", str(folder)], capture_output=True, text=True, check=True,
                         timeout=30).stdout
    return json.loads(out.strip().splitlines()[-1])


@pytest.mark.desktop
def test_a_new_project_is_a_folder_with_a_first_document(app, tmp_path):
    folder = tmp_path / "Trip notes"
    assert make(app, folder) == {"ok": True, "error": None}
    assert sorted(p.name for p in folder.iterdir()) == ["index.md"]
    assert (folder / "index.md").read_text().startswith("# Trip notes\n")


@pytest.mark.desktop
def test_a_new_project_never_replaces_anything(app, tmp_path):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "keep.md").write_text("mine")
    (tmp_path / "file.md").write_text("mine too")
    for name in ("taken", "file.md"):
        out = make(app, tmp_path / name)
        assert out["ok"] is False and "already there" in out["error"]
    assert (tmp_path / "taken" / "keep.md").read_text() == "mine"
    assert (tmp_path / "file.md").read_text() == "mine too"


def test_the_shell_switches_the_asking_window():
    lib = (TAURI / "src" / "lib.rs").read_text()
    body = lib.split("fn desktop_request", 1)[1].split("\n}\n", 1)[0]
    assert 'k == "in" && v == "new"' in body  # only `in=new` opens a new window
    assert '"/_desktop/new-project" => new_project(app, target)' in body
    switch = lib.split("fn switch_window", 1)[1].split("\n}\n", 1)[0]
    # the new origin is recorded before navigating, so the window's navigation check lets the new page in
    assert switch.index("Origins") < switch.index("window.navigate(url)") < switch.index("Sidecars")
