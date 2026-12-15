"""R10.2 Appearance: Light, Dark or System, chosen in Settings, saved in appearance.json (the user's folder), and
applied before the first paint: the server writes the choice into <html>, theme.js resolves "system"."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.host.appearance import Appearance
from mdq_reader.host.policy import UserPolicy

REPO = Path(__file__).resolve().parents[1]
WIKI = REPO / "samples" / "06-wiki"
TOKEN = "t" * 43


def test_default_is_system_and_choices_round_trip(tmp_path):
    a = Appearance(tmp_path / "home")
    assert a.load() == "system"
    a.save("dark")
    assert a.load() == "dark"
    assert json.loads((tmp_path / "home" / "appearance.json").read_text()) == {"version": 1, "theme": "dark"}
    with pytest.raises(ValueError):
        a.save("pink")


@pytest.mark.parametrize("content", ["{", '{"version": 2, "theme": "dark"}', '{"version": 1, "theme": "pink"}',
                                     "[]", "x" * 5000])
def test_a_damaged_file_means_system(tmp_path, content):
    (tmp_path / "appearance.json").write_text(content)
    assert Appearance(tmp_path).load() == "system"


def test_without_a_folder_the_choice_lives_in_memory():
    a = Appearance(None)
    a.save("light")
    assert a.load() == "light"


def client(home: Path | None) -> TestClient:
    app = create_app(WIKI, "index.mdq", Guard(8000, TOKEN), user=UserPolicy(home))
    return TestClient(app, base_url="http://127.0.0.1:8000", headers={"X-MDQ-Token": TOKEN})


def test_api_and_first_paint(tmp_path):
    c = client(tmp_path / "home")
    assert c.get("/api/appearance").json() == {"theme": "system", "stored": True, "desktop": False}  # desktop: R10.4
    assert '<html lang="en" data-theme-choice="system">' in c.get("/").text
    assert c.put("/api/appearance", json={"theme": "dark"}).json()["theme"] == "dark"
    assert '<html lang="en" data-theme-choice="dark">' in c.get("/").text
    assert c.put("/api/appearance", json={"theme": "<script>"}).status_code == 422
    assert c.put("/api/appearance", json={"theme": "dark", "x": 1}).status_code == 422


def test_the_theme_script_runs_before_anything_else():
    html = (REPO / "src" / "mdq_reader" / "static" / "index.html").read_text()
    head = html[: html.index("</head>")]
    assert head.index('<script src="/static/theme.js"></script>') < head.index("stylesheet")
    assert "defer" not in head[head.index("theme.js") - 40: head.index("theme.js") + 20]


# --- the page ---------------------------------------------------------------------------------------------


def theme(page) -> str:
    return page.evaluate("document.documentElement.dataset.theme")


@pytest.mark.browser
def test_system_follows_the_computer(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    w.page.emulate_media(color_scheme="light")
    assert theme(w.page) == "light"
    w.page.emulate_media(color_scheme="dark")
    expect(w.page.locator("html")).to_have_attribute("data-theme", "dark")
    assert w.page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(13, 17, 23)"


@pytest.mark.browser
def test_a_choice_applies_at_once_and_reaches_other_windows(serve, open_page):
    s = serve(WIKI, "index.mdq")
    one, two = open_page(s), open_page(s)
    for w in (one, two):
        w.page.emulate_media(color_scheme="light")
    one.page.keyboard.press(",")  # Settings
    one.page.locator("#mdqr-appearance input[value=dark]").check()
    expect(one.page.locator("html")).to_have_attribute("data-theme", "dark")
    assert theme(two.page) == "light"
    two.page.evaluate("window.dispatchEvent(new Event('focus'))")  # the user switches to the other window
    expect(two.page.locator("html")).to_have_attribute("data-theme", "dark")
    one.page.reload()  # a new page starts dark at once (written into <html> by the server)
    expect(one.page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    assert one.page.evaluate("document.documentElement.dataset.themeChoice") == "dark"
    assert one.errors == [] and two.errors == []


@pytest.mark.browser
def test_light_overrides_a_dark_computer(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    w.page.emulate_media(color_scheme="dark")
    w.page.keyboard.press(",")
    w.page.locator("#mdqr-appearance input[value=light]").check()
    expect(w.page.locator("html")).to_have_attribute("data-theme", "light")
    expect(w.page.locator("#mdqr-appearance input[value=light]")).to_be_checked()
