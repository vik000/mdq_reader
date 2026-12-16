"""R12.3: the Versions tab. It lists the versions of the file the document is saved in (the document itself, or the
whole package it is in): Current first, then newest first, the Original last. Clicking one renders it read-only
with a banner; viewing changes nothing on disk."""
from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

import pytest

from mdq_reader.host.versions import VersionStore
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
STATIC = REPO / "src" / "mdq_reader" / "static"


def clock():
    n = 0

    def tick():
        nonlocal n
        n += 1
        return f"2026-12-15T10:{n:02d}:00Z"
    return tick


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def project(tmp_path):
    (tmp_path / "part.md").write_text("Shared part as it is now.\n")
    (tmp_path / "index.md").write_text("# First draft\n\n![[part.md]]\n")
    store = VersionStore(tmp_path, clock())
    store.save("index.md", b"# Second draft\n\n![[part.md]]\n", base=None, note="better title")
    store.save("index.md", b"# Third draft\n\n![[part.md]]\n", base=None)
    return tmp_path


def test_list_is_newest_first_with_the_original_last(project):
    c = client(project, "index.md")
    data = c.get("/api/versions", params={"path": "index.md"}).json()
    assert data["file"] == "index.md" and data["package"] is False and data["problem"] is None
    assert [v["id"] for v in data["versions"]] == ["v0002", "v0001", "original"]
    assert [v["label"] for v in data["versions"]] == ["Version 2", "Version 1", "Original"]
    assert data["versions"][1]["note"] == "better title"
    third = b"# Third draft\n\n![[part.md]]\n"
    assert data["current"] == {"sha256": hashlib.sha256(third).hexdigest(), "size": len(third)}
    assert data["changed_outside"] is False


def test_a_file_without_versions_has_an_empty_list(project):
    c = client(project, "index.md")
    data = c.get("/api/versions", params={"path": "part.md"}).json()
    assert data["versions"] == [] and data["current"]["size"] > 0


def test_a_change_by_another_program_is_flagged(project):
    (project / "index.md").write_text("# Edited elsewhere\n")
    data = client(project, "index.md").get("/api/versions", params={"path": "index.md"}).json()
    assert data["changed_outside"] is True


def test_viewing_a_version_renders_it_with_the_project_as_it_is_now(project):
    c = client(project, "index.md")
    before = snapshot(project)
    r = c.post("/api/render", json={"path": "index.md", "version": "original"}).json()
    assert "First draft" in r["html"] and "Shared part as it is now." in r["html"]
    assert r["version"]["id"] == "original" and r["version"]["label"] == "Original"
    r = c.post("/api/render", json={"path": "index.md", "version": "v0001"}).json()
    assert "Second draft" in r["html"] and r["version"]["note"] == "better title"
    r = c.post("/api/render", json={"path": "index.md"}).json()
    assert "Third draft" in r["html"] and r["version"] is None
    assert snapshot(project) == before  # viewing writes nothing


def test_an_unknown_or_malformed_version(project):
    c = client(project, "index.md")
    r = c.post("/api/render", json={"path": "index.md", "version": "v0042"}).json()
    assert r["html"] == "" and r["diagnostics"][0]["code"] == "MDQ_READER_NO_VERSION"
    for bad in ["../index.md", "v1", "V0001", "index.json", "original/../x"]:
        assert c.post("/api/render", json={"path": "index.md", "version": bad}).status_code == 422


def test_a_tampered_version_is_not_shown(project):
    copy = project / ".mdq-reader/versions/index.md/v0001"
    copy.chmod(0o644)
    copy.write_text("# Tampered\n")
    r = client(project, "index.md").post("/api/render", json={"path": "index.md", "version": "v0001"}).json()
    assert r["html"] == "" and r["diagnostics"][0]["code"] == "MDQ_READER_BAD_VERSIONS"


def test_versions_outside_the_root_are_refused(project):
    c = client(project, "index.md")
    for path in ["../index.md", "/etc/hosts", ".mdq-reader/versions/index.md/index.json"]:
        assert c.get("/api/versions", params={"path": path}).status_code in (403, 404)


def test_a_package_document_lists_the_package_versions(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    shutil.copy(SAMPLES / "11-package-shelf" / "field-guide.mdq", tmp_path / "other.mdq")
    store = VersionStore(tmp_path, clock())
    store.save("report.mdq", (tmp_path / "other.mdq").read_bytes(), base=None, note="replaced")
    c = client(tmp_path, None)
    now = c.post("/api/render", json={"path": "report.mdq"}).json()
    data = c.get("/api/versions", params={"path": "report.mdq"}).json()  # R14: the package itself, whole
    assert data["file"] == "report.mdq" and data["package"] is True
    assert [v["id"] for v in data["versions"]] == ["v0001", "original"]
    # R14.2: a member lists its own history, then the whole-package versions of the project folder
    member = c.get("/api/versions", params={"path": now["path"]}).json()
    assert member["versions"] == [] and [v["id"] for v in member["folder"]] == ["project:v0001", "project:original"]
    old = c.post("/api/render", json={"path": "report.mdq", "version": "original"}).json()
    assert old["version"]["id"] == "original" and old["html"] and old["html"] != now["html"]


def test_page_markup():
    html = (STATIC / "index.html").read_text()
    right = html[html.index('id="mdqr-right"'):]
    assert right.index('id="mdqr-tab-data"') < right.index('id="mdqr-tab-versions"')
    assert 'id="mdqr-versions"' in right and 'role="tabpanel"' in right
    assert 'id="mdqr-version-banner"' in html
    assert "fetch(" not in (STATIC / "versions.js").read_text()  # api.js is the only file that fetches


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_browse_versions(serve, open_page, project):
    from playwright.sync_api import expect
    before = snapshot(project)
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Third draft")
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    expect(panel).to_be_visible()
    expect(p.locator("#mdqr-tab-versions")).to_have_attribute("aria-selected", "true")
    rows = panel.locator("li")
    expect(rows).to_have_count(4)
    assert [rows.nth(i).locator("b").inner_text() for i in range(4)] == ["Current", "Version 2", "Version 1",
                                                                       "Original"]
    expect(rows.nth(0).locator("button.version")).to_have_attribute("aria-current", "true")
    expect(rows.nth(2)).to_contain_text("better title")

    rows.nth(3).locator("button.version").click()  # the Original
    expect(p.locator("#mdqr-document h1")).to_have_text("First draft")
    banner = p.locator("#mdqr-version-banner")
    expect(banner).to_be_visible()
    expect(banner).to_contain_text(re.compile(r"Original of .*read-only"))
    expect(panel.locator("li[data-version=original] button.version")).to_have_attribute("aria-current", "true")

    p.click("#mdqr-version-back")
    expect(p.locator("#mdqr-document h1")).to_have_text("Third draft")
    expect(banner).to_be_hidden()

    panel.locator("li[data-version=v0001] button.version").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Second draft")
    p.keyboard.press("Escape")
    expect(p.locator("#mdqr-document h1")).to_have_text("Third draft")
    expect(banner).to_be_hidden()
    assert snapshot(project) == before
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_another_document_opens_as_it_is_now(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "other.md").write_text("# Other\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.keyboard.press("v")
    p.locator("#mdqr-versions li[data-version=original] button.version").click()
    expect(p.locator("#mdqr-version-banner")).to_be_visible()
    p.locator("#mdqr-tree button", has_text="other.md").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Other")
    expect(p.locator("#mdqr-version-banner")).to_be_hidden()
    expect(p.locator("#mdqr-versions")).to_contain_text("No older versions yet")
    assert w.errors == []
