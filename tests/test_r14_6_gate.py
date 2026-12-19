"""R14.6 Gate: History inside packages as a whole. The new routes keep the reader's rules (token, Host check, CSP
unchanged), encryption goes through mdq (the adapter), no plaintext of an encrypted package or history is ever
written, keys never leave the server's memory, and one session works end to end in a real browser: edit a package
twice, its history inside it, view and restore, encrypt the history, share without history."""
from __future__ import annotations

import hashlib
import io
import re
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import SECURITY_HEADERS, Guard
from mdq_reader.host import package_history as ph
from r5_helpers import TOKEN, client

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "mdq_reader"
SAMPLES = REPO / "samples" / "10-packages"
ZERO = "0" * 64
DOC = "report.mdq/document.md"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def project(tmp_path):
    shutil.copy(SAMPLES / "report.mdq", tmp_path / "report.mdq")
    shutil.copy(SAMPLES / "secret.mdq.age", tmp_path / "secret.mdq.age")
    return tmp_path


ROUTES = [
    ("post", "/api/packages/share", {"json": {"path": "report.mdq"}}),
    ("post", "/api/packages/history/encrypt", {"json": {"path": "report.mdq", "passphrase": "p", "base": ZERO}}),
    ("post", "/api/packages/history/unlock", {"json": {"path": "report.mdq", "passphrase": "p"}}),
    ("get", "/api/versions", {"params": {"path": DOC}}),
    ("post", "/api/versions/restore", {"json": {"path": DOC, "version": "original", "base": ZERO}}),
]


@pytest.mark.parametrize("method,url,kwargs", ROUTES)
def test_new_routes_need_the_token_and_the_right_host(project, method, url, kwargs):
    app = create_app(project, "report.mdq", Guard(8765, TOKEN))
    before = sorted(p.name for p in project.iterdir())
    plain = TestClient(app, base_url="http://127.0.0.1:8765")
    assert getattr(plain, method)(url, **kwargs).status_code == 401
    wrong = TestClient(app, base_url="http://evil.example:8765", headers={"X-MDQ-Token": TOKEN})
    assert getattr(wrong, method)(url, **kwargs).status_code == 400
    assert sorted(p.name for p in project.iterdir()) == before  # nothing was written


def test_the_csp_is_unchanged():
    assert SECURITY_HEADERS["Content-Security-Policy"] == (
        "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' blob:; "
        "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def test_only_the_adapter_imports_mdq_and_nothing_else_does_age():
    for py in SRC.rglob("*.py"):
        text = py.read_text(encoding="utf-8")
        if py.name != "mdq_adapter.py":
            assert not re.search(r"^\s*(import mdq\b|from mdq\b)", text, re.MULTILINE), py
        # one age implementation: mdq's (no pyrage, no age package)
        assert not re.search(r"^\s*(import (pyrage|age)\b|from (pyrage|age)\b)", text, re.MULTILINE), py
    for js in (SRC / "static").glob("*.js"):
        if js.name != "api.js":
            assert "fetch(" not in js.read_text(encoding="utf-8"), js.name


def test_the_writers_are_unchanged():
    writers = {py.relative_to(SRC).as_posix() for py in SRC.rglob("*.py")
               if re.search(r"_write_atomic\(|os\.replace\(|\.write_bytes\(|\.write_text\(", py.read_text())}
    assert writers <= {"cli.py", "host/versions.py", "host/drafts.py", "host/files.py", "host/snapshots.py",
                       "host/userdir.py", "host/policy.py", "host/audit.py", "host/appearance.py",
                       "host/manage.py"}, writers  # R20.5: renamed files keep their versions


def test_no_plaintext_of_an_encrypted_package_is_ever_written(project):
    c = client(project, None)
    assert c.post("/api/unlock", json={"path": "secret.mdq.age", "passphrase": "harbour cafe"}).json()["unlocked"]
    doc = "secret.mdq.age/pay.md"
    src = c.post("/api/source", json={"path": doc}).json()
    marker = "Plaintext marker 4417"
    c.put("/api/draft", params={"path": doc, "base": src["sha256"]}, content=marker.encode())
    r = c.put("/api/file", params={"path": doc, "base": src["sha256"]}, content=(src["text"] + marker).encode())
    assert r.status_code == 200, r.text
    c.post("/api/packages/share", json={"path": doc})
    for f in project.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            assert marker.encode() not in data and b"harbour cafe" not in data, f


def test_history_passphrase_is_never_written(project):
    c = client(project, None)
    src = c.post("/api/source", json={"path": DOC}).json()
    c.put("/api/file", params={"path": DOC, "base": src["sha256"]}, content=(src["text"] + "x\n").encode())
    base = sha((project / "report.mdq").read_bytes())
    key = "gate passphrase 991"
    assert c.post("/api/packages/history/encrypt", json={"path": DOC, "passphrase": key, "base": base}).status_code == 200
    for f in project.rglob("*"):
        assert not f.is_file() or key.encode() not in f.read_bytes(), f


def test_mdq_opens_a_package_with_a_history_and_with_an_encrypted_history(project):
    from mdq_reader.host.mdq_adapter import open_package
    c = client(project, None)
    src = c.post("/api/source", json={"path": DOC}).json()
    c.put("/api/file", params={"path": DOC, "base": src["sha256"]}, content=(src["text"] + "x\n").encode())
    assert open_package("report.mdq", (project / "report.mdq").read_bytes()).files
    base = sha((project / "report.mdq").read_bytes())
    c.post("/api/packages/history/encrypt", json={"path": DOC, "passphrase": "k", "base": base})
    opened = open_package("report.mdq", (project / "report.mdq").read_bytes())
    assert ph.SEALED in opened.files


# --- in a real browser --------------------------------------------------------------------------------------

def editor(page):
    return page.locator("#mdqr-editor .cm-content")


@pytest.mark.browser
def test_a_history_session(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "report.mdq"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_contain_text("Harbour cafe")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    for word in ("First", "Second"):
        editor(p).click()
        p.keyboard.press("ControlOrMeta+End")
        p.keyboard.type(f"\n{word} line.\n")
        expect(p.locator("#mdqr-document")).to_contain_text(f"{word} line.")
        p.keyboard.press("ControlOrMeta+s")
        expect(p.locator("#mdqr-status")).to_contain_text("Saved as Version")
    p.click("#mdqr-edit-close")
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    expect(panel).to_contain_text("kept inside report.mdq")
    expect(panel.locator("li[data-version=v0002]")).to_be_visible()
    panel.locator("li[data-version=v0001] button.version").click()
    expect(p.locator("#mdqr-document")).to_contain_text("First line.")
    expect(p.locator("#mdqr-document")).not_to_contain_text("Second line.")
    expect(panel.locator("li[data-version=v0001] button.version")).to_have_attribute("aria-current", "true")
    p.click("#mdqr-version-restore")
    panel.locator("li[data-version=v0001] .confirm button.yes").click()
    expect(panel.locator("li[data-version=v0003]")).to_contain_text("restored from version 1")
    panel.get_by_role("button", name="Encrypt history…").click()
    form = panel.locator("form.history-key")
    form.locator(".passphrase").fill("gate")
    form.locator(".again").fill("gate")
    form.get_by_role("button", name="Encrypt history").click()
    expect(panel).to_contain_text("History encrypted.")
    panel.get_by_role("button", name="Share without history").click()
    expect(panel.locator("p.shared")).to_contain_text("report (shared).mdq")
    with zipfile.ZipFile(io.BytesIO((project / "report (shared).mdq").read_bytes())) as z:
        assert not [n for n in z.namelist() if n.startswith(".mdq-reader/")]
        assert b"First line." in z.read("document.md") and b"Second line." not in z.read("document.md")
    assert w.errors == [] and w.dialogs == []
