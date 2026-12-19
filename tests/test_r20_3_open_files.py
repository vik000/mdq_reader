"""R20.3 The tree opens every kind of file: documents and packages in the reader, data files as text (as before),
pictures in the page (read-only, like a data file), and other files in their own app when the page runs in the
desktop app and the file is of a harmless kind (PDF, office files, media). The app decides: its SAFE_TO_OPEN list
in desktop/src-tauri/src/lib.rs; the page's OPENS_IN_APP list must be the same. Anything else is only listed."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "desktop" / "src-tauri" / "src" / "lib.rs"
EXPLORER = REPO / "src" / "mdq_reader" / "static" / "explorer.js"

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201e2216bc30000000049454e44ae426082"
)


def kinds_in(text: str, start: str) -> set[str]:
    body = text[text.index(start):]
    body = body[body.index("= ") :]
    body = body[: body.index("]")]
    return set(re.findall(r'"([a-z0-9]+)"', body))


def test_page_and_app_agree_on_what_opens():
    rust = kinds_in(LIB.read_text(encoding="utf-8"), "const SAFE_TO_OPEN")
    js = kinds_in(EXPLORER.read_text(encoding="utf-8"), "export const OPENS_IN_APP")
    assert rust == js and "pdf" in js and "docx" in js


@pytest.mark.parametrize("risky", ["svg", "html", "htm", "app", "command", "sh", "exe", "jar", "py", "scpt",
                                   "terminal", "pkg", "dmg", "docm", "xlsm", "webloc", "url", "workflow"])
def test_nothing_that_can_run_opens(risky):
    assert risky not in kinds_in(LIB.read_text(encoding="utf-8"), "const SAFE_TO_OPEN")


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pics").mkdir()
    (tmp_path / "pics/dot.png").write_bytes(PNG)
    (tmp_path / "report.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (tmp_path / "run.sh").write_text("echo hi\n")
    (tmp_path / "index.md").write_text("# Home\n")
    return tmp_path


@pytest.mark.browser
def test_a_picture_shows_in_the_page(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.locator("#mdqr-tree .image-file", has_text="dot.png").click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-source-path")).to_have_text("pics/dot.png")
    img = p.locator("#mdqr-source-text img.file-image")
    expect(img).to_have_attribute("alt", "dot.png")
    p.wait_for_function("() => document.querySelector('#mdqr-source-text img').naturalWidth === 1")
    expect(p.locator("#mdqr-source-edit")).to_be_hidden()  # a picture is not edited as text
    p.evaluate("import('/static/main.js').then(m => m.openDocument('index.md'))")
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_in_a_browser_other_files_are_only_listed(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-tree li[data-path='report.pdf'] .other-file")).to_have_count(1)
    assert p.locator("#mdqr-tree li[data-path='report.pdf'] button").count() == 0
    assert p.locator("#mdqr-tree li[data-path='run.sh'] button").count() == 0


@pytest.mark.browser
def test_in_the_app_harmless_files_open_in_their_own_app(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    asked: list[str] = []

    def as_app(route):  # the server says the page runs in the desktop app
        answer = route.fetch()
        body = answer.json()
        body["can_switch"] = True
        route.fulfill(response=answer, body=json.dumps(body))

    def desktop(route):  # the app takes these navigations; 204 keeps the page where it is
        asked.append(route.request.url)
        route.fulfill(status=204)

    p.route("**/api/projects*", as_app)
    p.route("**/_desktop/**", desktop)
    p.reload()
    expect(p.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    pdf = p.locator("#mdqr-tree li[data-path='report.pdf'] button.other-file.opens")
    expect(pdf).to_have_count(1)
    assert p.locator("#mdqr-tree li[data-path='run.sh'] button").count() == 0  # a script never opens
    pdf.click()
    for _ in range(20):
        if asked:
            break
        p.wait_for_timeout(50)
    assert any("/_desktop/open-file?path=report.pdf" in u for u in asked)
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")  # the page stays
