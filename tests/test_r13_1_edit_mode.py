"""R13.1 Edit mode: the document's source in an editor (CodeMirror 6, bundled once into static/vendor/codemirror/)
beside the preview. A fourth view in the switcher (Rendered, Plain, Source, Edit; E jumps there). The editor shows
the file exactly; a file it could not save byte for byte (not valid UTF-8, too big, mixed line endings, inside a
package) opens read-only and says why. Nothing is loaded from the network, and the CSP is unchanged: CodeMirror's
styles go into a constructable stylesheet in the editor's shadow root."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from mdq_reader.api.security import SECURITY_HEADERS
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "src" / "mdq_reader" / "static"
VENDOR = STATIC / "vendor"
SAMPLES = REPO / "samples"

DOC = "---\ntitle: Notes\n---\n# {{document.title}}\n\nSome *text*.\n\n:::columns\n::::column\nLeft.\n::::\n:::\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    (tmp_path / "crlf.md").write_bytes(b"# Windows\r\n\r\nLine two.\r\n")
    (tmp_path / "mixed.md").write_bytes(b"# Mixed\r\n\nLine two.\n")
    (tmp_path / "latin1.md").write_bytes("# Caf\xe9\n".encode("latin-1"))
    return tmp_path


# --- the source API says whether a file may be edited -------------------------------------------------------

def test_a_plain_file_is_editable(project):
    r = client(project, "index.md").post("/api/source", json={"path": "index.md"}).json()
    assert r["text"] == DOC and r["editable"] is True and r["read_only_reason"] is None
    assert r["sha256"] == hashlib.sha256(DOC.encode()).hexdigest()


def test_invalid_utf8_is_read_only(project):
    r = client(project, "index.md").post("/api/source", json={"path": "latin1.md"}).json()
    assert r["editable"] is False and "UTF-8" in r["read_only_reason"]


def test_a_too_big_file_is_read_only(project):
    (project / "big.md").write_bytes(b"x" * (2 * 1024 * 1024 + 10))
    r = client(project, "index.md").post("/api/source", json={"path": "big.md"}).json()
    assert r["truncated"] is True and r["editable"] is False and "too big" in r["read_only_reason"]


def test_a_package_member_is_editable_since_r13_7(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    c = client(tmp_path, None)
    doc = c.post("/api/render", json={"path": "report.mdq"}).json()["path"]
    r = c.post("/api/source", json={"path": doc}).json()
    assert r["text"] and r["editable"] is True  # R13.7: saved in its package (was read-only in R13.1)
    assert r["sha256"] == hashlib.sha256((tmp_path / "report.mdq").read_bytes()).hexdigest()


# --- the bundled editor -------------------------------------------------------------------------------------

def test_the_editor_is_vendored_from_the_lockfile():
    manifest = json.loads((VENDOR / "VENDOR.json").read_text())
    cm = manifest["packages"]["codemirror"]
    lock = REPO / "editor-src" / "package-lock.json"
    assert cm["lock_sha256"] == hashlib.sha256(lock.read_bytes()).hexdigest()
    assert "@codemirror/view" in cm["versions"] and "esbuild" not in cm["versions"]  # build tool, not shipped
    for name in ("codemirror/editor.js", "codemirror/LICENSES.txt"):
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == manifest["files"][name]
    licences = (VENDOR / "codemirror" / "LICENSES.txt").read_text()
    assert "@codemirror/view" in licences and "MIT" in licences


def test_the_bundle_loads_nothing_and_the_csp_is_unchanged():
    bundle = (VENDOR / "codemirror" / "editor.js").read_text()
    assert "fetch(" not in bundle and "XMLHttpRequest" not in bundle and "eval(" not in bundle
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    assert "style-src 'self';" in csp and "unsafe-inline' " not in csp.split("style-src-attr")[0]


def test_page_markup():
    html = (STATIC / "index.html").read_text()
    assert 'id="mdqr-edit"' in html and 'id="mdqr-editor"' in html and 'class="i-unlocked"' in html  # R14.8: the lock's open padlock (was the Edit icon)
    page = (STATIC / "editor.js").read_text()
    assert "attachShadow" in page and "fetch(" not in page
    assert (STATIC / "editor.css").is_file()


# --- in a real browser --------------------------------------------------------------------------------------

EDITOR_TEXT = """() => {
  const root = document.getElementById('mdqr-editor').shadowRoot;
  return [...root.querySelectorAll('.cm-line')].map((l) => l.textContent).join('\\n');
}"""


def editor(page):
    return page.locator("#mdqr-editor .cm-content")


@pytest.mark.browser
def test_e_opens_the_editor_with_the_file(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(p.locator("#mdqr-edit")).to_be_visible()
    expect(p.locator("#mdqr-lock")).to_have_attribute("aria-pressed", "true")  # R14.8: unlocked, split
    expect(editor(p)).to_be_visible()
    assert p.evaluate(EDITOR_TEXT) == DOC  # the last, empty line is a line of its own
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")  # the preview stays beside it
    expect(p.locator("#mdqr-edit-note")).to_have_text("")
    assert w.errors == [] and w.foreign == []  # no CSP refusal for CodeMirror's styles


@pytest.mark.browser
def test_typing_e_in_the_editor_types_it(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    editor(p).click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("eeep")
    expect(p.locator("#mdqr-edit")).to_be_visible()  # the page's E did not close the editor
    assert p.evaluate(EDITOR_TEXT).endswith("eeep")
    assert (project / "index.md").read_text() == DOC  # nothing is saved before R13.3's Cmd+S


@pytest.mark.browser
def test_the_lock_opens_and_closes_the_editor(serve, open_page, project):
    # R14.8: Edit left the view switcher; the lock beside it opens the editor (split from a rendered view)
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.locator("#mdqr-lock").click()
    expect(editor(p)).to_be_visible()
    expect(p.locator("#mdqr-document h1")).to_be_visible()
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-edit")).to_be_hidden()


@pytest.mark.browser
def test_done_leaves_edit_mode(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    p.locator("#mdqr-edit-close").click()
    expect(p.locator("#mdqr-edit")).to_be_hidden()
    expect(p.locator("#mdqr-source")).to_be_visible()  # R14.8: Lock keeps the layout, read-only


@pytest.mark.browser
def test_crlf_is_editable_but_mixed_endings_are_read_only(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "crlf.md"))
    p = w.page
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    expect(p.locator("#mdqr-edit-note")).to_have_text("")
    assert p.evaluate(EDITOR_TEXT) == "# Windows\n\nLine two.\n"
    w = open_page(serve(project, "mixed.md"))
    p = w.page
    p.keyboard.press("e")
    expect(p.locator("#mdqr-edit-note")).to_contain_text("mixes line endings")
    expect(editor(p)).to_have_attribute("contenteditable", "false")


@pytest.mark.browser
def test_invalid_utf8_opens_read_only(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "latin1.md"))
    p = w.page
    p.keyboard.press("e")
    expect(p.locator("#mdqr-edit-note")).to_contain_text("UTF-8")
    expect(editor(p)).to_have_attribute("contenteditable", "false")
