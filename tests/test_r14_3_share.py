"""R14.3 Share without history: a copy of a package with the reader's data (`.mdq-reader/`, its history) left out,
written beside it as "<name> (shared).mdq" (a number is added if taken; nothing is overwritten). An encrypted package
stays encrypted to the same key. The package itself is not changed."""
from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import pytest

from mdq_reader.host.mdq_adapter import age_decrypt
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples" / "10-packages"
DOC = "report.mdq/document.md"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def names(data: bytes) -> list[str]:
    return zipfile.ZipFile(io.BytesIO(data)).namelist()


@pytest.fixture
def project(tmp_path):
    (tmp_path / "shelf").mkdir()
    shutil.copy(SAMPLES / "report.mdq", tmp_path / "shelf" / "report.mdq")
    shutil.copy(SAMPLES / "secret.mdq.age", tmp_path / "secret.mdq.age")
    return tmp_path


def edit(c, path, package_file):
    src = c.post("/api/source", json={"path": path}).json()
    r = c.put("/api/file", params={"path": path, "base": src["sha256"]},
              content=(src["text"] + "\nSecret draft wording.\n").encode())
    assert r.status_code == 200, r.text
    r = c.put("/api/file", params={"path": path, "base": sha(package_file.read_bytes())},
              content=(src["text"] + "\nFinal wording.\n").encode())
    assert r.status_code == 200, r.text


def test_a_copy_without_history_beside_the_package(project):
    c = client(project, None)
    package = project / "shelf" / "report.mdq"
    edit(c, "shelf/report.mdq/document.md", package)
    before = package.read_bytes()
    assert any(n.startswith(".mdq-reader/") for n in names(before))
    r = c.post("/api/packages/share", json={"path": "shelf/report.mdq/document.md"})
    assert r.status_code == 200, r.text
    assert r.json() == {"path": "shelf/report (shared).mdq", "renamed": False}
    shared = (project / "shelf" / "report (shared).mdq").read_bytes()
    assert not [n for n in names(shared) if n.startswith(".mdq-reader/")]
    assert b"Secret draft wording" not in shared
    assert [n for n in names(before) if not n.startswith(".mdq-reader/")] == names(shared)
    z = zipfile.ZipFile(io.BytesIO(shared))
    assert z.read("document.md").endswith(b"Final wording.\n")
    assert package.read_bytes() == before  # the package itself is untouched
    rendered = c.post("/api/render", json={"path": "shelf/report (shared).mdq"}).json()
    assert "Final wording." in rendered["html"]


def test_nothing_is_overwritten(project):
    c = client(project, None)
    first = c.post("/api/packages/share", json={"path": "shelf/report.mdq"}).json()
    second = c.post("/api/packages/share", json={"path": "shelf/report.mdq"}).json()
    assert first["path"] == "shelf/report (shared).mdq"
    assert second == {"path": "shelf/report (shared) 2.mdq", "renamed": True}


def test_an_encrypted_package_is_shared_encrypted(project):
    c = client(project, None)
    locked = c.post("/api/packages/share", json={"path": "secret.mdq.age"})
    assert locked.status_code == 423
    assert c.post("/api/unlock", json={"path": "secret.mdq.age", "passphrase": "harbour cafe"}).json()["unlocked"]
    edit(c, "secret.mdq.age/pay.md", project / "secret.mdq.age")
    r = c.post("/api/packages/share", json={"path": "secret.mdq.age/pay.md"}).json()
    assert r["path"] == "secret (shared).mdq.age"
    shared = (project / "secret (shared).mdq.age").read_bytes()
    assert shared.startswith(b"age-encryption.org/v1")
    inner = age_decrypt(shared, passphrase="harbour cafe")
    assert names(inner) == ["manifest.yaml", "pay.md"]
    assert b"Final wording." in zipfile.ZipFile(io.BytesIO(inner)).read("pay.md")


def test_only_packages_are_shared(project):
    (project / "note.md").write_text("# Note\n")
    c = client(project, None)
    assert c.post("/api/packages/share", json={"path": "note.md"}).status_code == 404
    assert c.post("/api/packages/share", json={"path": "../x.mdq"}).status_code == 404


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_share_from_the_versions_tab(serve, open_page, project):
    from playwright.sync_api import expect
    c = client(project, None)
    edit(c, "shelf/report.mdq/document.md", project / "shelf" / "report.mdq")
    w = open_page(serve(project, "shelf/report.mdq"))
    p = w.page
    expect(p.locator("#mdqr-document")).to_contain_text("Final wording.")
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    panel.get_by_role("button", name="Share without history").click()
    expect(panel.locator("p.shared")).to_have_text("Saved a copy without history: shelf/report (shared).mdq")
    assert (project / "shelf" / "report (shared).mdq").is_file()
    assert w.errors == [] and w.dialogs == []
