"""R13.4 Watch files: a render says which files the document was compiled from (`files`), the page asks for their
hashes every 1.5 s (`POST /api/fingerprints`) and reloads what changed on disk. With unsaved edits to a changed
file, it asks: Keep mine (the next save goes over theirs, which the versions keep) or Reload theirs. Its own saves
are not reported."""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub/part.md").write_text("Part on disk.\n")
    (tmp_path / "index.md").write_text("# On disk\n\n![[sub/part.md]]\n")
    return tmp_path


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_a_render_lists_the_files_it_read(project):
    r = client(project, "index.md").post("/api/render", json={"path": "index.md"}).json()
    assert next(iter(r["files"])) == "index.md" and "sub/part.md" in r["files"]
    assert r["files"]["sub/part.md"] == sha(b"Part on disk.\n")


def test_a_missing_import_is_watched_too(project):
    (project / "index.md").write_text("# On disk\n\n![[later.md]]\n")
    r = client(project, "index.md").post("/api/render", json={"path": "index.md"}).json()
    assert r["html"] == "" and r["files"]["later.md"] is None  # created later, the page notices


def test_a_package_document_watches_its_package(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    c = client(tmp_path, None)
    r = c.post("/api/render", json={"path": "report.mdq"}).json()
    assert r["files"] == {"report.mdq": sha((tmp_path / "report.mdq").read_bytes())}
    f = c.post("/api/fingerprints", json={"paths": [r["path"], "report.mdq"]}).json()["fingerprints"]
    assert f[r["path"]] == f["report.mdq"] == sha((tmp_path / "report.mdq").read_bytes())


def test_fingerprints_are_the_files_hashes(project):
    c = client(project, "index.md")
    f = c.post("/api/fingerprints", json={"paths": ["index.md", "./sub/part.md", "gone.md"]}).json()["fingerprints"]
    assert f == {"index.md": sha((project / "index.md").read_bytes()),
                 "./sub/part.md": sha(b"Part on disk.\n"), "gone.md": None}


def test_a_change_of_the_same_size_is_seen(project):
    c = client(project, "index.md")
    before = c.post("/api/fingerprints", json={"paths": ["sub/part.md"]}).json()["fingerprints"]["sub/part.md"]
    part = project / "sub/part.md"
    stat = part.stat()
    part.write_text("Part ON disk.\n")  # same size
    os.utime(part, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    after = c.post("/api/fingerprints", json={"paths": ["sub/part.md"]}).json()["fingerprints"]["sub/part.md"]
    assert after == sha(b"Part ON disk.\n") != before


@pytest.mark.parametrize("path", ["../index.md", "/etc/hosts", ".mdq-reader/drafts/index.md.json", "sub", "a\\b"])
def test_nothing_outside_the_project_is_answered(project, path):
    (project / ".mdq-reader/drafts").mkdir(parents=True)
    (project / ".mdq-reader/drafts/index.md.json").write_text("{}")
    f = client(project, "index.md").post("/api/fingerprints", json={"paths": [path]}).json()["fingerprints"]
    assert f == {path: None}


def test_not_through_a_link_out_of_the_project(project, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (elsewhere / "secret.md").write_text("x")
    (project / "link.md").symlink_to(elsewhere / "secret.md")
    f = client(project, "index.md").post("/api/fingerprints", json={"paths": ["link.md"]}).json()["fingerprints"]
    assert f == {"link.md": None}


def test_fingerprints_are_bounded(project):
    c = client(project, "index.md")
    assert c.post("/api/fingerprints", json={"paths": [f"f{i}.md" for i in range(201)]}).status_code == 422


# --- in a real browser --------------------------------------------------------------------------------------

def editor(page):
    return page.locator("#mdqr-editor .cm-content")


def open_editor(p):
    from playwright.sync_api import expect
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    editor(p).click()
    p.keyboard.press("ControlOrMeta+Home")
    p.keyboard.press("End")


@pytest.mark.browser
def test_the_document_reloads_when_it_changes_on_disk(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    (project / "index.md").write_text("# Changed elsewhere\n\n![[sub/part.md]]\n")
    expect(p.locator("#mdqr-document h1")).to_have_text("Changed elsewhere")
    expect(p.locator("#mdqr-status")).to_have_text("Reloaded: index.md changed on disk")
    (project / "sub/part.md").write_text("Part changed too.\n")
    expect(p.locator("#mdqr-document")).to_contain_text("Part changed too.")
    assert w.errors == []


@pytest.mark.browser
def test_the_editor_without_edits_shows_their_text(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    open_editor(p)
    (project / "index.md").write_text("# Theirs\n")
    expect(editor(p)).to_have_text("# Theirs")
    expect(p.locator("#mdqr-document h1")).to_have_text("Theirs")
    expect(p.locator("#mdqr-edit-banner")).to_be_hidden()
    assert w.errors == []


@pytest.mark.browser
def test_unsaved_edits_ask_and_keep_mine_saves_over_theirs(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    open_editor(p)
    p.keyboard.type(" mine")
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk mine")
    (project / "index.md").write_text("# Theirs\n")
    banner = p.locator("#mdqr-edit-banner")
    expect(banner).to_contain_text("index.md was changed on disk")
    expect(editor(p)).to_contain_text("# On disk mine")  # nothing is replaced while the user decides
    banner.get_by_role("button", name="Keep mine").click()
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")  # no second question (no 409)
    assert (project / "index.md").read_text() == "# On disk mine\n\n![[sub/part.md]]\n"
    assert (project / ".mdq-reader/versions/index.md/original").read_text() == "# Theirs\n"
    assert w.errors == []


@pytest.mark.browser
def test_our_own_save_is_not_reported(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    open_editor(p)
    p.keyboard.type(" saved")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    p.wait_for_timeout(3500)  # two watch rounds
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    expect(p.locator("#mdqr-edit-banner")).to_be_hidden()
    assert w.errors == []
