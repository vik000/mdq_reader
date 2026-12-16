"""R14.2 Versions from the package: for a document in a `.mdq` package, the Versions tab lists that member's history
kept inside the package (newest first, the Original last), then the whole-package versions the project folder kept
before ("project:<id>"). Viewing, comparing and restoring work on the member's text; a restore is saved like any
edit, so it is recorded in the package's history too. The package's own path keeps R12's whole-package versions."""
from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import pytest

from mdq_reader.host import package_history as ph
from mdq_reader.host.versions import VersionStore
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
REPORT = SAMPLES / "10-packages" / "report.mdq"
DOC = "report.mdq/document.md"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def member(project, name="document.md") -> bytes:
    return zipfile.ZipFile(io.BytesIO((project / "report.mdq").read_bytes())).read(name)


@pytest.fixture
def project(tmp_path):
    shutil.copy(REPORT, tmp_path / "report.mdq")
    return tmp_path


def save(c, project, change, note=""):
    base = sha((project / "report.mdq").read_bytes())
    text = c.post("/api/source", json={"path": DOC}).json()["text"]
    r = c.put("/api/file", params={"path": DOC, "base": base, "note": note}, content=change(text).encode())
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def saved(project):
    c = client(project, None)
    save(c, project, lambda t: t.replace("Prepared by", "Written by", 1), "one")
    save(c, project, lambda t: t + "\nTwo.\n", "two")
    return c


def test_a_member_lists_its_own_history(project, saved):
    data = saved.get("/api/versions", params={"path": DOC}).json()
    assert data["history"] == "package" and data["file"] == "document.md" and data["package_file"] == "report.mdq"
    assert [v["id"] for v in data["versions"]] == ["v0002", "v0001", "original"]
    assert [v["note"] for v in data["versions"]] == ["two", "one", "before the first change"]
    assert data["current"]["sha256"] == sha((project / "report.mdq").read_bytes())  # what a restore sends back
    assert data["changed_outside"] is False and data["problem"] is None
    assert [v["id"] for v in data["folder"]] == ["project:original"]  # the package's original, kept once


def test_view_an_older_version_of_the_member(project, saved):
    old = saved.post("/api/render", json={"path": DOC, "version": "original"}).json()
    assert old["version"]["id"] == "original" and "Prepared by" in old["html"] and "Two." not in old["html"]
    v1 = saved.post("/api/render", json={"path": DOC, "version": "v0001"}).json()
    assert "Written by" in v1["html"] and "Two." not in v1["html"]
    whole = saved.post("/api/render", json={"path": DOC, "version": "project:original"}).json()
    assert whole["version"]["label"] == "Package original (project folder)" and "Prepared by" in whole["html"]
    missing = saved.post("/api/render", json={"path": DOC, "version": "v0009"}).json()
    assert missing["version"] is None and missing["diagnostics"][0]["code"] == "MDQ_READER_NO_VERSION"


def test_compare_two_versions_of_the_member(saved):
    r = saved.post("/api/versions/compare", json={"path": DOC, "a": "original", "b": "current"}).json()
    assert r["file"] == "document.md" and [f["name"] for f in r["files"]] == ["document.md"]
    lines = [(x["op"], x["text"]) for x in r["files"][0]["lines"]]
    assert ("+", "Two.") in lines and any(op == "-" and "Prepared by" in t for op, t in lines)
    same = saved.post("/api/versions/compare", json={"path": DOC, "a": "v0002", "b": "current"}).json()
    assert same["identical"] is True
    mixed = saved.post("/api/versions/compare", json={"path": DOC, "a": "project:original", "b": "v0001"}).json()
    assert mixed["a"]["label"] == "Package original (project folder)" and not mixed["identical"]


def test_restore_a_version_of_the_member(project, saved):
    base = saved.get("/api/versions", params={"path": DOC}).json()["current"]["sha256"]
    r = saved.post("/api/versions/restore", json={"path": DOC, "version": "original", "base": base})
    assert r.status_code == 200, r.text
    assert r.json()["version"]["id"] == "v0003" and r.json()["sha256"] == sha((project / "report.mdq").read_bytes())
    assert member(project) == zipfile.ZipFile(REPORT).read("document.md")
    history = ph.parse(member(project, ph.history_member("document.md")), "document.md")
    assert history[-1].version.note == "restored from the original"
    # stale hash: nothing written
    r = saved.post("/api/versions/restore", json={"path": DOC, "version": "v0001", "base": base})
    assert r.status_code == 409 and r.json()["error"]["code"] == "MDQ_READER_CHANGED_ON_DISK"


def test_restore_the_member_from_a_project_folder_version(project):
    other = (SAMPLES / "11-package-shelf" / "field-guide.mdq").read_bytes()
    VersionStore(project, lambda: "2026-12-15T10:00:00Z").save("report.mdq", REPORT.read_bytes(), base=None, note="r12")
    c = client(project, None)
    save(c, project, lambda t: t + "\nNew.\n")
    base = sha((project / "report.mdq").read_bytes())
    data = c.get("/api/versions", params={"path": DOC}).json()
    assert [v["id"] for v in data["folder"]] == ["project:v0001", "project:original"]
    r = c.post("/api/versions/restore", json={"path": DOC, "version": "project:v0001", "base": base})
    assert r.status_code == 200 and member(project) == zipfile.ZipFile(REPORT).read("document.md")
    assert r.json()["version"]["note"] == "restored from package version 1 (project folder)"
    assert other  # the sample exists (used by the R12 tests of whole packages)


def test_project_ids_are_only_for_package_members(tmp_path):
    (tmp_path / "note.md").write_text("# One\n")
    c = client(tmp_path, None)
    r = c.post("/api/versions/compare", json={"path": "note.md", "a": "project:original", "b": "current"})
    assert r.status_code == 404
    r = c.post("/api/render", json={"path": "note.md", "version": "project:original"}).json()
    assert r["version"] is None


def test_a_damaged_history_is_a_problem_not_an_error(project, saved):
    data = (project / "report.mdq").read_bytes()
    from mdq_reader.host.package_writer import rewrite
    (project / "report.mdq").write_bytes(rewrite(data, {ph.history_member("document.md"): b"not json"}))
    listed = saved.get("/api/versions", params={"path": DOC}).json()
    assert listed["versions"] == [] and "damaged" in listed["problem"]


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_versions_tab_for_a_package_member(serve, open_page, project, saved):
    from playwright.sync_api import expect
    w = open_page(serve(project, "report.mdq"))
    p = w.page
    expect(p.locator("#mdqr-document")).to_contain_text("Two.")
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    expect(panel).to_contain_text("Versions of document.md, kept inside report.mdq.")
    expect(panel.locator(".privacy")).to_contain_text("Anyone who unzips the package")
    expect(panel.locator("ul.versions").first.locator("li")).to_have_count(4)  # Current, v2, v1, Original
    expect(panel.locator("h3.versions-folder")).to_have_text("Saved in the project folder")
    panel.locator("li[data-version=v0001] button.version").click()
    expect(p.locator("#mdqr-document")).to_contain_text("Written by")
    expect(p.locator("#mdqr-document")).not_to_contain_text("Two.")
    expect(panel.locator("li[data-version=v0001] button.version")).to_have_attribute("aria-current", "true")
    p.click("#mdqr-version-restore")
    panel.locator("li[data-version=v0001] .confirm button.yes").click()
    expect(p.locator("#mdqr-version-banner")).to_be_hidden()
    expect(panel.locator("li[data-version=v0003]")).to_contain_text("restored from version 1")
    assert b"Two." not in member(project)
    assert w.errors == [] and w.dialogs == []
