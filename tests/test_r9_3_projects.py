"""R9.3 Projects view: the user's project folders (the folders in the shell's recent.json), the shown one first.
In the desktop app the page asks the app to show one by navigating to `/_desktop/open-project?path=...`, which the
shell takes before it loads; in a browser the server answers 204 and the page stays."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard, new_token
from mdq_reader.host.policy import UserPolicy
from mdq_reader.host.projects import list_projects
from mdq_reader.launch import bind_loopback
from test_r7_3_shell import TAURI, find_app

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
WIKI = (SAMPLES / "06-wiki").resolve()
LOOSE = (SAMPLES / "13-loose-documents").resolve()
TOKEN = "t" * 43

@pytest.fixture(autouse=True)
def own_app_folder(monkeypatch, tmp_path):
    """The app under test never touches the user's real settings, recent list or reopened windows, even if it is
    an old build that ignores a check flag and starts for real (R9.9: seen on Victor's Mac)."""
    monkeypatch.setenv("MDQ_READER_HOME", str(tmp_path / "app-home"))



def write_recent(folder: Path, entries: list[dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "recent.json").write_text(json.dumps({"version": 1, "entries": entries}))


def entry(path: Path | str, kind: str = "folder") -> dict:
    return {"path": str(path), "kind": kind, "opened": 1}


def test_folders_from_the_recent_list_with_the_shown_one_first(tmp_path):
    user = tmp_path / "user"
    write_recent(user, [entry(LOOSE), entry(WIKI / "index.mdq", "file"), entry(SAMPLES / "10-packages" /
                 "secret.mdq.age", "package"), entry(WIKI), entry(tmp_path / "gone")])
    found = list_projects(user, WIKI)
    assert [(p.name, p.current, p.missing) for p in found] == [
        ("06-wiki", True, False), ("13-loose-documents", False, False), ("gone", False, True)]


def test_the_shown_project_is_listed_without_a_recent_list(tmp_path):
    assert [(p.name, p.current) for p in list_projects(None, WIKI)] == [("06-wiki", True)]
    assert [p.name for p in list_projects(tmp_path / "nothing-here", WIKI)] == ["06-wiki"]


@pytest.mark.parametrize("content", ["", "{", "[]", '{"version": 2, "entries": []}', '{"version": 1, "entries": 5}',
                                     '{"version": 1, "entries": [{"path": "relative", "kind": "folder"}]}',
                                     '{"version": 1, "entries": [{"path": 5, "kind": "folder"}]}'])
def test_a_damaged_recent_list_is_ignored(tmp_path, content):
    (tmp_path / "recent.json").write_text(content)
    assert [p.name for p in list_projects(tmp_path, WIKI)] == ["06-wiki"]


def test_a_linked_recent_list_is_ignored(tmp_path):
    real = tmp_path / "real.json"
    real.write_text(json.dumps({"version": 1, "entries": [entry(LOOSE)]}))
    (tmp_path / "user").mkdir()
    os.symlink(real, tmp_path / "user" / "recent.json")
    assert [p.name for p in list_projects(tmp_path / "user", WIKI)] == ["06-wiki"]


def api(tmp_path: Path, desktop: bool) -> TestClient:
    user = tmp_path / "user"
    write_recent(user, [entry(LOOSE)])
    app = create_app(WIKI, "index.mdq", Guard(8000, TOKEN), user=UserPolicy(user), desktop=desktop)
    return TestClient(app, base_url="http://127.0.0.1:8000", headers={"X-MDQ-Token": TOKEN})


def test_api_projects(tmp_path):
    out = api(tmp_path, desktop=False).get("/api/projects").json()
    assert out["can_switch"] is False
    assert [p["name"] for p in out["projects"]] == ["06-wiki", "13-loose-documents"]
    assert set(out["projects"][0]) == {"name", "path", "where", "current", "missing"}
    assert api(tmp_path, desktop=True).get("/api/projects").json()["can_switch"] is True


def test_api_projects_needs_the_token(tmp_path):
    c = api(tmp_path, desktop=False)
    assert c.get("/api/projects", headers={"X-MDQ-Token": "wrong"}).status_code == 401


def test_a_desktop_request_that_reaches_the_server_changes_nothing(tmp_path):
    r = api(tmp_path, desktop=False).get("/_desktop/open-project", params={"path": str(LOOSE)})
    assert r.status_code == 204 and r.content == b""


def test_the_sidecar_says_it_can_switch():
    text = (REPO / "src" / "mdq_reader" / "sidecar.py").read_text()
    assert "desktop=True" in text


# --- the page ---------------------------------------------------------------------------------------------


class DesktopServed:
    """A real server as the sidecar runs it (desktop=True) with a user folder."""

    def __init__(self, root: Path, entry: str, user: Path, desktop: bool = True):
        self.sock = bind_loopback()
        self.port = self.sock.getsockname()[1]
        self.token = new_token()
        self.base = f"http://127.0.0.1:{self.port}"
        self.url = f"{self.base}/#t={self.token}"
        app = create_app(root, entry, Guard(self.port, self.token), user=UserPolicy(user), desktop=desktop)
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", server_header=False))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.02)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


@pytest.fixture
def desktop_page(browser, tmp_path):
    servers, contexts = [], []

    def go(desktop: bool = True):
        user = tmp_path / "user"
        write_recent(user, [entry(LOOSE), entry(tmp_path / "gone")])
        s = DesktopServed(WIKI, "index.mdq", user, desktop)
        servers.append(s)
        ctx = browser.new_context()
        contexts.append(ctx)
        page = ctx.new_page()
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "/_desktop/" in r.url else None)
        page.goto(s.url)
        expect(page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
        page.click("[data-view=projects]")
        expect(page.locator("#mdqr-projects li")).to_have_count(3)
        return page, s, asked

    yield go
    for c in contexts:
        c.close()
    for s in servers:
        s.stop()


@pytest.mark.browser
def test_the_projects_view_lists_the_projects(desktop_page):
    page, _, _ = desktop_page()
    items = page.locator("#mdqr-projects li")
    assert items.nth(0).get_attribute("class") == "current"
    assert "this window" in items.nth(0).inner_text()
    assert items.nth(2).get_attribute("class") == "missing" and items.nth(2).locator("button").is_disabled()
    expect(page.locator("#mdqr-open-folder")).to_be_visible()


@pytest.mark.browser
def test_clicking_a_project_asks_the_app_and_the_page_stays(desktop_page):
    page, s, asked = desktop_page()
    page.locator("#mdqr-projects .project", has_text="13-loose-documents").click()
    page.wait_for_timeout(300)
    assert asked == [f"{s.base}/_desktop/open-project?path={LOOSE.as_posix().replace('/', '%2F')}"]
    assert page.url.startswith(s.base + "/") and "_desktop" not in page.url  # 204: nothing loaded
    expect(page.locator("#mdqr-document h1")).to_have_text("Lighthouse wiki")
    page.click("#mdqr-open-folder")
    page.wait_for_timeout(300)
    assert asked[-1] == f"{s.base}/_desktop/open-folder"


@pytest.mark.browser
def test_in_a_browser_the_list_is_information_only(desktop_page):
    page, _, asked = desktop_page(desktop=False)
    assert page.locator("#mdqr-projects .project", has_text="13-loose-documents").is_disabled()
    expect(page.locator("#mdqr-projects-note")).to_contain_text("desktop app")
    expect(page.locator("#mdqr-open-folder")).to_be_hidden()  # R11.3: the actions are hidden, not absent
    assert asked == []


# --- the shell --------------------------------------------------------------------------------------------


@pytest.mark.desktop
def test_the_shell_takes_desktop_requests_from_its_own_server_only():
    app = find_app()
    if app is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    import subprocess

    urls = ["http://127.0.0.1:41000/_desktop/open-folder", "http://127.0.0.1:41000/_desktop/open-project?path=/x",
            "http://127.0.0.1:41001/_desktop/open-folder", "http://127.0.0.1:41000/source/_desktop/open-folder"]
    out = json.loads(subprocess.run([str(app), "--classify-link", "http://127.0.0.1:41000/", *urls],
                                    capture_output=True, text=True, check=True, timeout=30).stdout)
    assert out == {urls[0]: "desktop", urls[1]: "desktop", urls[2]: "refuse", urls[3]: "stay"}


def test_requests_are_taken_only_from_in_window_navigation_and_only_for_known_folders():
    lib = (TAURI / "src" / "lib.rs").read_text()
    # R11.3: the window's origin is looked up by its label (a window can switch project, and so server)
    assert ".on_navigation(move |to| follow_link(&app_for_nav, &label_for_nav, to, true))" in lib
    assert "follow_link(&app_for_new, &label_for_new, &to, false);" in lib
    body = lib.split("fn desktop_request", 1)[1].split("\n}\n", 1)[0]
    assert "Some(entry) if entry.kind == Kind::Folder" in body and ".find(&path)" in body
