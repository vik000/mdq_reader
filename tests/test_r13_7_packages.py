"""R13.7 Packages: a member of a `.mdq` package is edited like any file and saved INTO its package. The reader
rewrites the ZIP with that member replaced (host/package_writer.py), mdq must open the result and read the member
back as written, and the whole package is saved as a new version. Encrypted packages stay read-only."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from mdq_reader.host.package_writer import PackageWriteError, replace_member
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
REPORT = SAMPLES / "10-packages" / "report.mdq"
DOC = "report.mdq/document.md"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def project(tmp_path):
    shutil.copy(REPORT, tmp_path / "report.mdq")
    return tmp_path


def put(c, path, body, base, note=""):
    return c.put("/api/file", params={"path": path, "base": base, "note": note}, content=body)


# --- the writer -------------------------------------------------------------------------------------------------

def test_only_the_member_changes():
    data = REPORT.read_bytes()
    new = replace_member(data, "sections/team.md", b"Team: new.\n")
    old, out = zipfile.ZipFile(io.BytesIO(data)), zipfile.ZipFile(io.BytesIO(new))
    assert [i.filename for i in out.infolist()] == [i.filename for i in old.infolist()]  # same order
    for a, b in zip(old.infolist(), out.infolist(), strict=True):
        assert (b.compress_type, b.date_time, b.external_attr) == (a.compress_type, a.date_time, a.external_attr)
        if a.filename != "sections/team.md":
            assert out.read(b) == old.read(a)
    assert out.read("sections/team.md") == b"Team: new.\n"


def test_only_an_existing_member_is_replaced():
    with pytest.raises(PackageWriteError, match="no member"):
        replace_member(REPORT.read_bytes(), "sections/new.md", b"x")


def test_an_encrypted_package_is_not_written():
    with pytest.raises(PackageWriteError, match="encrypted"):
        replace_member((SAMPLES / "10-packages" / "secret.mdq.age").read_bytes(), "document.md", b"x")


def test_not_a_zip_is_refused():
    with pytest.raises(PackageWriteError, match="not a ZIP"):
        replace_member(b"PK\x03\x04 not really", "document.md", b"x")


def test_duplicate_member_names_are_refused():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("document.md", "a")
        with pytest.warns(UserWarning, match="Duplicate name"):
            z.writestr("document.md", "b")
    with pytest.raises(PackageWriteError, match="same name"):
        replace_member(out.getvalue(), "document.md", b"x")


# --- the API ----------------------------------------------------------------------------------------------------

def test_a_member_is_saved_in_its_package_as_a_new_version(project):
    c = client(project, None)
    base = sha((project / "report.mdq").read_bytes())
    src = c.post("/api/source", json={"path": DOC}).json()
    assert src["editable"] is True and src["sha256"] == base
    text = src["text"].replace("Prepared by", "Written by", 1)
    r = put(c, DOC, text.encode(), base, "a typo")
    assert r.status_code == 200, r.text
    saved = (project / "report.mdq").read_bytes()
    assert r.json()["sha256"] == sha(saved) and r.json()["version"]["label"] == "Version 1"
    assert zipfile.ZipFile(io.BytesIO(saved)).read("document.md").decode() == text
    assert "Written by Ana Lima" in c.post("/api/render", json={"path": "report.mdq"}).json()["html"]
    # R14: the project folder keeps only the package's original; the versions are inside the package
    index = json.loads((project / ".mdq-reader/versions/report.mdq/index.json").read_text())
    assert [e["note"] for e in index["entries"]] == ["before the first change"]
    assert (project / ".mdq-reader/versions/report.mdq/original").read_bytes() == REPORT.read_bytes()
    inside = json.loads(zipfile.ZipFile(io.BytesIO(saved)).read(".mdq-reader/history/document.md.json"))
    assert [e["note"] for e in inside["entries"]] == ["before the first change", "a typo"]


def test_a_data_member_is_saved_too(project):
    c = client(project, None)
    base = sha((project / "report.mdq").read_bytes())
    src = c.post("/api/source", json={"path": "report.mdq/data/months.yaml"}).json()
    assert src["editable"] is True
    assert put(c, "report.mdq/data/months.yaml", src["text"].encode() + b"# checked\n", base).status_code == 200


def test_a_package_mdq_would_refuse_is_not_saved(project):
    c = client(project, None)
    before = (project / "report.mdq").read_bytes()
    r = put(c, "report.mdq/manifest.yaml", b"format: not-mdq\n", sha(before))
    assert r.status_code == 400 and r.json()["error"]["code"] == "MDQ_READER_BAD_PACKAGE"
    assert (project / "report.mdq").read_bytes() == before
    assert not (project / ".mdq-reader/versions").exists()


def test_a_package_changed_on_disk_is_409(project):
    c = client(project, None)
    r = put(c, DOC, b"# Mine\n", "0" * 64)
    assert r.status_code == 409 and r.json()["error"]["current"] == sha(REPORT.read_bytes())
    assert (project / "report.mdq").read_bytes() == REPORT.read_bytes()


def test_a_new_member_is_not_added(project):
    r = put(client(project, None), "report.mdq/sections/new.md", b"x", sha(REPORT.read_bytes()))
    assert r.status_code in (400, 404) and (project / "report.mdq").read_bytes() == REPORT.read_bytes()


def test_an_encrypted_package_stays_read_only(tmp_path):
    # R14.4 (edited on purpose): read-only while it is LOCKED; once unlocked it is saved (test_r14_4_*)
    shutil.copy(SAMPLES / "10-packages" / "secret.mdq.age", tmp_path / "secret.mdq.age")
    c = client(tmp_path, None)
    doc = "secret.mdq.age/document.md"
    src = c.post("/api/source", json={"path": doc}).json()
    assert src.get("editable") is not True
    before = (tmp_path / "secret.mdq.age").read_bytes()
    r = put(c, doc, b"# x\n", sha(before))
    assert r.status_code == 423 and "unlock" in r.json()["error"]["message"]
    assert (tmp_path / "secret.mdq.age").read_bytes() == before


def test_a_draft_of_another_package_member_previews(project):
    c = client(project, None)
    manifest = zipfile.ZipFile(project / "report.mdq").read("manifest.yaml").decode()
    typed = manifest.replace("Harbour cafe", "Typed cafe", 1)
    assert typed != manifest
    r = c.post("/api/render", json={"path": DOC, "drafts": {"report.mdq/manifest.yaml": typed}}).json()
    assert r["diagnostics"] == [] and "Typed cafe" in r["html"]


# --- in a real browser --------------------------------------------------------------------------------------

def editor(page):
    return page.locator("#mdqr-editor .cm-content")


@pytest.mark.browser
def test_edit_a_package_member_and_save(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "report.mdq"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_contain_text("Harbour cafe")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    picker = p.locator("#mdqr-edit-file")
    expect(picker.locator("option")).to_contain_text(["report.mdq/document.md (document)", "report.mdq/sections/team.md"])
    editor(p).click()
    p.keyboard.press("ControlOrMeta+Home")
    p.keyboard.press("End")
    p.keyboard.type(" (edited)")
    expect(p.locator("#mdqr-document h1")).to_contain_text("(edited)")  # live preview inside the package
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    doc = zipfile.ZipFile(project / "report.mdq").read("document.md").decode()
    assert "(edited)" in doc.splitlines()[0] or "(edited)" in doc
    p.wait_for_timeout(2000)  # a watch round: our own save is not reported
    expect(p.locator("#mdqr-edit-banner")).to_be_hidden()
    assert w.errors == []
