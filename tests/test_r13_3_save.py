"""R13.3 Save, unsaved marker, drafts: Cmd+S (or Save) writes the editor's text as a new version, with the note
typed beside it; a file changed on disk since gets "Keep mine / Reload theirs"; unsaved text is kept on the server
as a draft (`/api/draft`, beside the project, never the file) and offered back the next time the file is edited."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text("# On disk\n\nBody.\n")
    return tmp_path


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- the drafts API ---------------------------------------------------------------------------------------------

def test_no_draft_at_first(project):
    assert client(project, "index.md").get("/api/draft", params={"path": "index.md"}).json() == {
        "path": "index.md", "draft": None}


def test_a_draft_is_kept_beside_the_project_and_never_in_the_file(project):
    c = client(project, "index.md")
    base = sha((project / "index.md").read_bytes())
    r = c.put("/api/draft", params={"path": "index.md", "base": base}, content="# Typed é\n".encode())
    assert r.status_code == 200
    assert (project / "index.md").read_text() == "# On disk\n\nBody.\n"
    kept = json.loads((project / ".mdq-reader/drafts/index.md.json").read_text(encoding="utf-8"))
    assert kept["text"] == "# Typed é\n" and kept["base"] == base and kept["file"] == "index.md"
    d = c.get("/api/draft", params={"path": "index.md"}).json()["draft"]
    assert d["text"] == "# Typed é\n" and d["base"] == base and d["at"]
    assert c.delete("/api/draft", params={"path": "index.md"}).json() == {"path": "index.md", "deleted": True}
    assert c.get("/api/draft", params={"path": "index.md"}).json()["draft"] is None
    assert c.delete("/api/draft", params={"path": "index.md"}).json()["deleted"] is False
    assert not (project / ".mdq-reader/versions").exists()  # a draft is not a version


@pytest.mark.parametrize("path", ["../index.md", ".mdq-reader/x.md", "missing.md", "picture.png", ".hidden.md"])
def test_drafts_only_for_files_the_reader_may_save(project, path):
    (project / "picture.png").write_bytes(b"\x89PNG")
    (project / ".hidden.md").write_text("x")
    c = client(project, "index.md")
    r = c.put("/api/draft", params={"path": path, "base": "0" * 64}, content=b"x")
    assert r.status_code in (403, 404)
    assert not list((project / ".mdq-reader").rglob("*.json")) if (project / ".mdq-reader").exists() else True


def test_a_package_member_has_a_draft_since_r13_7(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    c = client(tmp_path, None)
    doc = c.post("/api/render", json={"path": "report.mdq"}).json()["path"]
    assert c.put("/api/draft", params={"path": doc, "base": "0" * 64}, content=b"x").status_code == 200
    assert (tmp_path / ".mdq-reader/drafts/report.mdq/document.md.json").is_file()


def test_a_draft_is_utf8_text(project):
    c = client(project, "index.md")
    r = c.put("/api/draft", params={"path": "index.md", "base": "0" * 64}, content=b"\xff\xfe")
    assert r.status_code == 400 and r.json()["error"]["code"] == "MDQ_READER_BAD_REQUEST"


def test_a_bad_base_is_refused(project):
    c = client(project, "index.md")
    assert c.put("/api/draft", params={"path": "index.md", "base": "nope"}, content=b"x").status_code == 422


OTHER_FILE = b'{"version": 1, "file": "other.md", "base": "x", "at": "x", "text": "x"}'


@pytest.mark.parametrize("damage", [b"not json", b'{"version": 1}', OTHER_FILE, b"[]"])
def test_a_damaged_draft_is_ignored_and_replaced(project, damage):
    folder = project / ".mdq-reader/drafts"
    folder.mkdir(parents=True)
    (folder / "index.md.json").write_bytes(damage)
    c = client(project, "index.md")
    assert c.get("/api/draft", params={"path": "index.md"}).json()["draft"] is None
    assert c.put("/api/draft", params={"path": "index.md", "base": "0" * 64}, content=b"new").status_code == 200
    assert c.get("/api/draft", params={"path": "index.md"}).json()["draft"]["text"] == "new"


def test_a_draft_is_not_read_through_a_link(project, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (project / ".mdq-reader").mkdir()
    (project / ".mdq-reader/drafts").symlink_to(elsewhere, target_is_directory=True)
    c = client(project, "index.md")
    assert c.put("/api/draft", params={"path": "index.md", "base": "0" * 64}, content=b"x").status_code == 403
    assert list(elsewhere.iterdir()) == []


# --- in a real browser --------------------------------------------------------------------------------------

def editor(page):
    return page.locator("#mdqr-editor .cm-content")


def open_editor(w):
    from playwright.sync_api import expect
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    editor(p).click()
    p.keyboard.press("ControlOrMeta+Home")
    p.keyboard.press("End")
    return p


@pytest.mark.browser
def test_cmd_s_saves_a_new_version_with_its_note(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = open_editor(w)
    expect(p.locator("#mdqr-edit-save")).to_be_disabled()
    p.keyboard.type(" and saved")
    expect(p.locator("#mdqr-edit")).to_have_class("edit dirty")
    expect(p.locator("#mdqr-edit-save")).to_be_enabled()
    expect(p).to_have_title("● index.md · mdq-reader")
    p.locator("#mdqr-edit-message").fill("my note")
    editor(p).click()
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "index.md").read_text() == "# On disk and saved\n\nBody.\n"
    expect(p.locator("#mdqr-edit")).to_have_class("edit")
    expect(p).to_have_title("index.md · mdq-reader")
    expect(p.locator("#mdqr-edit-message")).to_have_value("")
    index = json.loads((project / ".mdq-reader/versions/index.md/index.json").read_text())
    assert [e["note"] for e in index["entries"]][-1] == "my note"
    assert not (project / ".mdq-reader/drafts/index.md.json").exists()
    assert w.errors == []


@pytest.mark.browser
def test_a_file_changed_on_disk_asks_keep_mine_or_reload_theirs(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = open_editor(w)
    p.keyboard.type(" mine")
    (project / "index.md").write_text("# Theirs\n")
    p.locator("#mdqr-edit-save").click()
    banner = p.locator("#mdqr-edit-banner")
    expect(banner).to_contain_text("changed on disk")
    w.errors.clear()  # the browser logs the 409 response itself
    banner.get_by_role("button", name="Keep mine").click()
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "index.md").read_text() == "# On disk mine\n\nBody.\n"
    index = json.loads((project / ".mdq-reader/versions/index.md/index.json").read_text())
    assert [e["id"] for e in index["entries"]] == ["original", "v0001"]
    assert (project / ".mdq-reader/versions/index.md/original").read_text() == "# Theirs\n"  # theirs is kept
    assert w.errors == []


@pytest.mark.browser
def test_reload_theirs_drops_my_edits(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = open_editor(w)
    p.keyboard.type(" mine")
    (project / "index.md").write_text("# Theirs\n")
    p.keyboard.press("ControlOrMeta+s")
    p.locator("#mdqr-edit-banner").get_by_role("button", name="Reload theirs").click()
    w.errors.clear()  # the browser logs the 409 response itself
    expect(editor(p)).to_have_text("# Theirs")
    expect(p.locator("#mdqr-document h1")).to_have_text("Theirs")
    expect(p.locator("#mdqr-edit")).to_have_class("edit")
    assert (project / "index.md").read_text() == "# Theirs\n"
    assert w.errors == []


@pytest.mark.browser
def test_unsaved_edits_are_kept_and_offered_back(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = open_editor(w)
    p.keyboard.type(" kept")
    p.locator("#mdqr-edit-close").click()
    expect(p.locator("#mdqr-status")).to_contain_text("Unsaved edits kept")
    draft = project / ".mdq-reader/drafts/index.md.json"
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    for _ in range(50):
        if draft.exists():
            break
        p.wait_for_timeout(100)
    assert json.loads(draft.read_text())["text"].startswith("# On disk kept")
    assert (project / "index.md").read_text() == "# On disk\n\nBody.\n"
    p.reload()  # a new page (as after a crash or a closed window)
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    p.keyboard.press("e")
    banner = p.locator("#mdqr-edit-banner")
    expect(banner).to_contain_text("Unsaved edits from")
    banner.get_by_role("button", name="Restore").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk kept")
    expect(p.locator("#mdqr-edit")).to_have_class("edit dirty")
    assert w.errors == []


@pytest.mark.browser
def test_discard_forgets_the_draft(serve, open_page, project):
    from playwright.sync_api import expect
    folder = project / ".mdq-reader/drafts"
    folder.mkdir(parents=True)
    (folder / "index.md.json").write_text(json.dumps({
        "version": 1, "file": "index.md", "base": "0" * 64, "at": "2026-12-15T21:00:00Z", "text": "# Old draft\n"}))
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    p.keyboard.press("e")
    banner = p.locator("#mdqr-edit-banner")
    expect(banner).to_contain_text("The file has changed since.")
    banner.get_by_role("button", name="Discard").click()
    expect(banner).to_be_hidden()
    for _ in range(50):
        if not (folder / "index.md.json").exists():
            break
        p.wait_for_timeout(100)
    assert not (folder / "index.md.json").exists()
    expect(editor(p)).to_contain_text("# On disk")
    assert w.errors == []
