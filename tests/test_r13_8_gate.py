"""R13.8 Gate: Source editing as a whole. The new routes keep the reader's rules (token, Host check, CSP unchanged,
nothing outside the root), every write still goes through the version store, and one end-to-end session works in
a real browser: new document, edit with live preview, save, a change on disk, a package member."""
from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import SECURITY_HEADERS, Guard
from r5_helpers import TOKEN, client

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "mdq_reader"
SAMPLES = REPO / "samples"
ZERO = "0" * 64


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text("# Home\n")
    return tmp_path


ROUTES = [
    ("put", "/api/draft", {"params": {"path": "index.md", "base": ZERO}, "content": b"x"}),
    ("get", "/api/draft", {"params": {"path": "index.md"}}),
    ("delete", "/api/draft", {"params": {"path": "index.md"}}),
    ("post", "/api/fingerprints", {"json": {"paths": ["index.md"]}}),
    ("post", "/api/documents", {"params": {"name": "x"}}),
    ("get", "/api/recent-documents", {}),
    ("put", "/api/file", {"params": {"path": "index.md", "base": ZERO}, "content": b"x"}),
]


@pytest.mark.parametrize("method,url,kwargs", ROUTES)
def test_new_routes_need_the_token_and_the_right_host(project, method, url, kwargs):
    app = create_app(project, "index.md", Guard(8765, TOKEN))
    plain = TestClient(app, base_url="http://127.0.0.1:8765")
    assert getattr(plain, method)(url, **kwargs).status_code == 401
    wrong = TestClient(app, base_url="http://evil.example:8765", headers={"X-MDQ-Token": TOKEN})
    assert getattr(wrong, method)(url, **kwargs).status_code == 400
    assert sorted(p.name for p in project.iterdir()) == ["index.md"]  # nothing was written


def test_the_csp_is_unchanged_by_the_editor():
    assert SECURITY_HEADERS["Content-Security-Policy"] == (
        "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' blob:; "
        "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def test_only_api_js_fetches_and_only_the_adapter_imports_mdq():
    for js in (SRC / "static").glob("*.js"):
        if js.name != "api.js":
            assert "fetch(" not in js.read_text(encoding="utf-8"), js.name
    for py in SRC.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        if py.name != "mdq_adapter.py":
            assert not re.search(r"^\s*(import mdq\b|from mdq\b)", text, re.MULTILINE), py


def test_file_content_is_written_only_by_the_version_store_and_new_documents():
    """Saving (documents, data, package members) goes through VersionStore.save; the other writers make new files
    (drops R9.5, new documents R13.6), the reader's own files (drafts, versions, snapshots, settings) or, for
    cli.py (a dev tool), the HTML file asked for with -o."""
    writers = {py.relative_to(SRC).as_posix() for py in SRC.rglob("*.py")
               if re.search(r"_write_atomic\(|os\.replace\(|\.write_bytes\(|\.write_text\(", py.read_text())}
    assert writers <= {"cli.py", "host/versions.py", "host/drafts.py", "host/files.py", "host/snapshots.py",
                       "host/userdir.py", "host/policy.py", "host/audit.py", "host/appearance.py",
                       "host/manage.py"}, writers  # R20.5: renamed files keep their versions


def test_a_save_round_trip_keeps_every_byte(project):
    text = "# Home\r\n\r\nCRLF and café, kept.\r\n"
    (project / "index.md").write_bytes(text.encode())
    c = client(project, "index.md")
    src = c.post("/api/source", json={"path": "index.md"}).json()
    assert src["editable"] and src["text"] == text
    edited = text.replace("kept.", "kept twice.")
    r = c.put("/api/file", params={"path": "index.md", "base": src["sha256"]}, content=edited.encode())
    assert r.status_code == 200 and (project / "index.md").read_bytes() == edited.encode()
    assert (project / ".mdq-reader/versions/index.md/original").read_bytes() == text.encode()


# --- one session in a real browser ------------------------------------------------------------------------------

def editor(page):
    return page.locator("#mdqr-editor .cm-content")


@pytest.mark.browser
def test_an_editing_session(serve, open_page, project):
    from playwright.sync_api import expect
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", project / "report.mdq")
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    # a new document, typed into with a live preview, saved
    p.keyboard.press("ControlOrMeta+Alt+KeyN")
    expect(p.locator("#mdqr-tree li.new-entry input")).to_be_focused()  # R20.4: named in place in the tree
    p.keyboard.type("Diary")
    p.keyboard.press("Enter")
    expect(editor(p)).to_be_focused()
    p.keyboard.type("Hello {{document.title}}.")
    expect(p.locator("#mdqr-document")).to_contain_text("Hello Diary.")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "Diary.mdq").read_text().endswith("Hello {{document.title}}.")
    # changed by another program: reloaded in the editor and the preview
    (project / "Diary.mdq").write_text('---\ntitle: "Diary"\n---\n\n# Changed elsewhere\n')
    expect(p.locator("#mdqr-document h1")).to_have_text("Changed elsewhere")
    expect(editor(p)).to_contain_text("# Changed elsewhere")
    # a package member, saved into its package
    expect(p.locator("#mdqr-tree")).to_be_visible()  # R20.4: new pages are made in the Files pane itself
    p.locator('#mdqr-tree li[data-path="report.mdq"] .file').click()
    expect(p.locator("#mdqr-edit-file")).to_have_value("report.mdq/document.md")
    editor(p).click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("\nAdded in the reader.\n")
    expect(p.locator("#mdqr-document")).to_contain_text("Added in the reader.")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    member = zipfile.ZipFile(io.BytesIO((project / "report.mdq").read_bytes())).read("document.md").decode()
    assert "Added in the reader." in member
    index = json.loads((project / ".mdq-reader/versions/report.mdq/index.json").read_text())
    assert len(index["entries"]) == 1  # R14 (edited on purpose): the original; the versions are in the package
    assert w.errors == []
