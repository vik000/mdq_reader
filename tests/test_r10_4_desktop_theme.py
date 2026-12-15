"""R10.4 The desktop app follows the Appearance: the shell reads `appearance.json` (written by the reader's server,
R10.2) and gives the title bars, menus, dialogs and the start window the same Light, Dark or System. The page tells
the app when the choice changes by asking `/_desktop/appearance` (only in the app); the shell reads the file."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.host.appearance import Appearance
from mdq_reader.host.policy import UserPolicy
from test_r1_6_browser import browser, playwright  # noqa: F401  (fixtures)
from test_r7_3_shell import alive, children_of, env, find_app, needs_display, wait_for

REPO = Path(__file__).resolve().parents[1]
WIKI = REPO / "samples" / "06-wiki"
START = REPO / "desktop" / "ui" / "index.html"
TOKEN = "t" * 43


@pytest.fixture(scope="module")
def app() -> Path:
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


def shell_reads(app: Path, home: Path) -> dict:
    done = subprocess.run([str(app), "--appearance-check"], capture_output=True, text=True, timeout=30, check=True,
                          env={**os.environ, "MDQ_READER_HOME": str(home)})
    return json.loads(done.stdout.strip().splitlines()[-1])


# --- the shell reads what the server writes ---------------------------------------------------------------


@pytest.mark.desktop
def test_the_shell_reads_the_servers_choice(app, tmp_path):
    home = tmp_path / "home"
    assert shell_reads(app, home) == {"theme": "system", "window": None}
    for theme, window in (("dark", "dark"), ("light", "light"), ("system", None)):
        Appearance(home).save(theme)  # exactly what Settings > Appearance does
        assert shell_reads(app, home) == {"theme": theme, "window": window}


@pytest.mark.desktop
@pytest.mark.parametrize("content", ['{"theme": "pink"}', "{", '{"theme": 3}', "[]", "x" * (2 * 1024 * 1024)])
def test_a_damaged_file_means_system(app, tmp_path, content):
    home = tmp_path / "home"
    home.mkdir()
    (home / "appearance.json").write_text(content)
    assert shell_reads(app, home) == {"theme": "system", "window": None}


@pytest.mark.desktop
@needs_display
def test_the_app_starts_in_dark(app, tmp_path):
    """The app applies the choice before its first window (no crash in the native theme call)."""
    Appearance(tmp_path / "home").save("dark")
    proc = subprocess.Popen(["xvfb-run", "-a", str(app), str(WIKI)], env=env(tmp_path, MDQ_READER_DEV_PYTHON=sys.executable),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        pid: list[int] = []

        def started() -> bool:
            found = subprocess.run(["pgrep", "-f", "-s", str(proc.pid), f"^{app}"], capture_output=True, text=True,
                                   check=False).stdout.split()
            pid[:] = [int(p) for p in found]
            return bool(pid) and any("mdq_reader.sidecar" in Path(f"/proc/{c}/cmdline").read_bytes().decode(errors="replace")
                                     for c in children_of(pid[0]))

        assert wait_for(started), "the app did not open its window"
        assert alive(pid[0])
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(10)


def test_the_start_window_may_ask_for_the_appearance():
    caps = json.loads((REPO / "desktop" / "src-tauri" / "capabilities" / "start.json").read_text())
    assert "allow-appearance" in caps["permissions"] and caps["windows"] == ["start"]


# --- the page tells the app (only in the app) --------------------------------------------------------------


def client(desktop: bool) -> TestClient:
    return TestClient(create_app(WIKI, "index.mdq", Guard(8000, TOKEN), user=UserPolicy(None), desktop=desktop),
                      base_url="http://127.0.0.1:8000", headers={"X-MDQ-Token": TOKEN})


@pytest.mark.parametrize("desktop", [False, True])
def test_the_server_says_whether_the_page_is_in_the_app(desktop):
    assert client(desktop).get("/api/appearance").json()["desktop"] is desktop


def watch_desktop_requests(page, desktop: bool) -> list[str]:
    """Pretend (or not) that the page runs in the app, and record its `/_desktop/` requests."""
    asked: list[str] = []

    def answer(route):
        response = route.fetch()
        body = response.json()
        body["desktop"] = desktop
        route.fulfill(response=response, json=body)

    def desktop_request(route):
        asked.append(route.request.url.split("/_desktop/", 1)[1])
        route.fulfill(status=204)  # the app takes it before it loads: the page stays

    page.route(re.compile(r".*/api/appearance$"), answer)
    page.route(re.compile(r".*/_desktop/.*"), desktop_request)
    return asked


@pytest.mark.browser
@pytest.mark.parametrize("desktop", [False, True])
def test_a_new_choice_is_passed_to_the_app(serve, open_page, desktop):
    w = open_page(serve(WIKI, "index.mdq"))
    asked = watch_desktop_requests(w.page, desktop)
    w.page.keyboard.press(",")  # Settings
    w.page.locator("#mdqr-appearance input[value=dark]").check()
    expect(w.page.locator("html")).to_have_attribute("data-theme", "dark")
    for _ in range(40):  # the request follows the save
        if asked:
            break
        w.page.wait_for_timeout(50)
    assert asked == (["appearance"] if desktop else [])
    expect(w.page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))  # still on the document
    w.page.unroute_all(behavior="ignoreErrors")  # a late refresh (on focus) must not outlive the test


# --- the start window --------------------------------------------------------------------------------------

FAKE_APP = """
window.__appearance = %s;
window.__TAURI__ = { core: { invoke: async (cmd) => cmd === 'appearance' ? window.__appearance
                                                : cmd === 'recent_list' ? [] : undefined } };
"""


@pytest.mark.browser
@pytest.mark.parametrize(("choice", "computer", "theme", "looks"), [
    ("dark", "light", "dark", "dark"),
    ("light", "dark", "light", "light"),
    ("system", "dark", None, "dark"),
    ("system", "light", None, "light"),
])
def test_the_start_window_follows(browser, choice, computer, theme, looks):  # noqa: F811
    page = browser.new_page(color_scheme=computer)
    page.add_init_script(FAKE_APP % json.dumps(choice))
    page.goto(START.as_uri())
    if theme:
        expect(page.locator("html")).to_have_attribute("data-theme", theme)
    else:
        page.wait_for_timeout(200)
        assert page.evaluate("document.documentElement.dataset.theme") is None
    text = page.evaluate("getComputedStyle(document.querySelector('h1')).color")
    brightness = sum(int(v) for v in re.findall(r"[\d.]+", text)[:3]) / 3
    assert (brightness > 128) == (looks == "dark"), text  # light text on the dark canvas
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == (theme or "light dark")
    page.close()


@pytest.mark.browser
def test_the_start_window_changes_when_the_app_says(browser):  # noqa: F811
    page = browser.new_page(color_scheme="light")
    page.add_init_script(FAKE_APP % json.dumps("light"))
    page.goto(START.as_uri())
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    page.evaluate("window.__appearance = 'dark'; window.dispatchEvent(new Event('mdqr-appearance'))")  # as the app does
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.close()
