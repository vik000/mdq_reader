"""R12.5: restore. Any version, the Original included, is written back as a NEW version after a confirmation:
byte-identical to the chosen one, history one longer, the Original untouched, nothing deleted."""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from mdq_reader.host.versions import VersionStore, versions_folder
from r5_helpers import client

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def project(tmp_path):
    (tmp_path / "note.md").write_bytes(b"# One\n")
    store = VersionStore(tmp_path, lambda: "2026-12-15T10:00:00Z")
    store.save("note.md", b"# Two\n", base=None)
    store.save("note.md", b"# Three\n", base=None)
    return tmp_path


def history(c, path="note.md"):
    return c.get("/api/versions", params={"path": path}).json()


def test_restore_the_original(project):
    c = client(project, "note.md")
    before = [(v["id"], v["sha256"]) for v in history(c)["versions"]]
    r = c.post("/api/versions/restore", json={"path": "note.md", "version": "original", "base": sha(b"# Three\n")})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["version"]["id"] == "v0003" and data["version"]["note"] == "restored from the original"
    assert (project / "note.md").read_bytes() == b"# One\n"
    after = history(c)["versions"]
    assert len(after) == len(before) + 1
    assert [(v["id"], v["sha256"]) for v in after[1:]] == before  # nothing deleted or rewritten
    assert (project / versions_folder("note.md") / "original").read_bytes() == b"# One\n"
    assert "One" in c.post("/api/render", json={"path": "note.md"}).json()["html"]


def test_restore_a_numbered_version(project):
    c = client(project, "note.md")
    r = c.post("/api/versions/restore", json={"path": "note.md", "version": "v0001", "base": sha(b"# Three\n")})
    assert r.json()["version"]["note"] == "restored from version 1"
    assert (project / "note.md").read_bytes() == b"# Two\n"


def test_a_stale_base_restores_nothing(project):
    (project / "note.md").write_bytes(b"# Edited elsewhere\n")
    c = client(project, "note.md")
    r = c.post("/api/versions/restore", json={"path": "note.md", "version": "original", "base": sha(b"# Three\n")})
    assert r.status_code == 409 and r.json()["error"]["current"] == sha(b"# Edited elsewhere\n")
    assert (project / "note.md").read_bytes() == b"# Edited elsewhere\n"
    assert len(history(c)["versions"]) == 3


def test_bad_requests(project):
    c = client(project, "note.md")
    base = sha(b"# Three\n")
    assert c.post("/api/versions/restore", json={"path": "note.md", "version": "v0042", "base": base}).status_code == 404
    for body in ({"path": "note.md", "version": "current", "base": base},
                 {"path": "note.md", "version": "../x", "base": base},
                 {"path": "note.md", "version": "original", "base": "nope"},
                 {"path": "note.md", "version": "original"}):
        assert c.post("/api/versions/restore", json=body).status_code == 422
    r = c.post("/api/versions/restore", json={"path": "../note.md", "version": "original", "base": base})
    assert r.status_code in (403, 404)
    assert (project / "note.md").read_bytes() == b"# Three\n"


def test_restore_a_package_whole(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    original = (tmp_path / "report.mdq").read_bytes()
    other = (SAMPLES / "11-package-shelf" / "field-guide.mdq").read_bytes()
    VersionStore(tmp_path, lambda: "2026-12-15T10:00:00Z").save("report.mdq", other, base=None)
    c = client(tmp_path, None)
    shown = c.post("/api/render", json={"path": "report.mdq"}).json()["path"]
    # R14: the package's own path restores it whole (a member's path restores that member)
    r = c.post("/api/versions/restore", json={"path": "report.mdq", "version": "original", "base": sha(other)})
    assert r.status_code == 200 and r.json()["file"] == "report.mdq"
    assert (tmp_path / "report.mdq").read_bytes() == original
    assert c.post("/api/render", json={"path": "report.mdq"}).json()["path"] != shown  # the old package again


@pytest.mark.browser
def test_restore_in_the_page(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "note.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Three")
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    row = panel.locator("li[data-version=original]")
    row.locator("button.restore").click()
    expect(row.locator(".confirm")).to_contain_text("Restore Original as a new version?")
    row.locator(".confirm button.no").click()  # Cancel: nothing happens
    expect(row.locator(".confirm")).to_have_count(0)
    assert (project / "note.md").read_bytes() == b"# Three\n"

    row.locator("button.restore").click()
    row.locator(".confirm button.yes").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("One")
    expect(p.locator("#mdqr-status")).to_have_text("Restored as Version 3")
    expect(panel.locator("li")).to_have_count(5)  # Current, v3, v2, v1, Original
    expect(panel.locator("li[data-version=v0003]")).to_contain_text("restored from the original")
    assert (project / "note.md").read_bytes() == b"# One\n"

    # from the banner of a version being viewed
    panel.locator("li[data-version=v0002] button.version").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Three")
    p.click("#mdqr-version-restore")
    panel.locator("li[data-version=v0002] .confirm button.yes").click()
    expect(p.locator("#mdqr-version-banner")).to_be_hidden()
    expect(p.locator("#mdqr-document h1")).to_have_text("Three")
    assert (project / "note.md").read_bytes() == b"# Three\n"
    assert w.errors == [] and w.dialogs == []


@pytest.mark.browser
def test_restore_after_a_change_on_disk_asks_again(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "note.md"))
    p = w.page
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    expect(panel.locator("li")).to_have_count(4)
    (project / "note.md").write_bytes(b"# Elsewhere\n")
    panel.locator("li[data-version=original] button.restore").click()
    panel.locator("li[data-version=original] .confirm button.yes").click()
    expect(panel.locator(".bad")).to_contain_text("changed on disk")
    assert (project / "note.md").read_bytes() == b"# Elsewhere\n"
    expect(panel.locator("li[data-version=current]")).to_contain_text("changed outside the reader")
    w.errors.clear()  # the browser logs the 409 response itself
