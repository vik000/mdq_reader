"""R14.4 Save encrypted packages: once unlocked (R6.4), a member of a `.mdq.age` package is edited and saved like any
member. The reader decrypts the package with the key the user gave, rewrites the archive (the member and its history
inside), encrypts it again to the same key (the same passphrase, or the recipients of the identities given) and
checks that mdq opens the result with that key. The history is inside the encryption. Drafts of its members stay in
memory, never on disk in plaintext. Locked, it stays read-only."""
from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import pytest

from mdq_reader.host import package_history as ph
from mdq_reader.host.mdq_adapter import KeyRejected, age_decrypt
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples" / "10-packages"
PASS = "harbour cafe"
SECRET = "secret.mdq.age"
DOC = "secret.mdq.age/pay.md"
KEYED_DOC = "keyed.mdq.age/document.md"
IDENTITY = (SAMPLES / "sample-identity.txt").read_text()
IDS = [line for line in IDENTITY.split() if line.startswith("AGE-SECRET-KEY-1")]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def project(tmp_path):
    for name in ("secret.mdq.age", "keyed.mdq.age"):
        shutil.copy(SAMPLES / name, tmp_path / name)
    return tmp_path


def unlocked(project, **key):
    c = client(project, None)
    body = key or {"passphrase": PASS}
    path = SECRET if "passphrase" in body else "keyed.mdq.age"
    assert c.post("/api/unlock", json={"path": path, **body}).json()["unlocked"]
    return c


def archive(project, name=SECRET, **key) -> zipfile.ZipFile:
    data = (project / name).read_bytes()
    return zipfile.ZipFile(io.BytesIO(age_decrypt(data, **(key or {"passphrase": PASS}))))


def put(c, path, body, base, note=""):
    return c.put("/api/file", params={"path": path, "base": base, "note": note}, content=body)


def test_unlocked_it_is_editable_and_saved_encrypted_again(project):
    c = unlocked(project)
    src = c.post("/api/source", json={"path": DOC}).json()
    assert src["editable"] is True and src["save_warning"] is None  # a passphrase: nothing is lost
    before = (project / SECRET).read_bytes()
    r = put(c, DOC, (src["text"] + "\nEdited.\n").encode(), src["sha256"], "first")
    assert r.status_code == 200, r.text
    saved = (project / SECRET).read_bytes()
    assert saved.startswith(b"age-encryption.org/v1") and saved != before and r.json()["sha256"] == sha(saved)
    assert b"Edited." not in saved and b".mdq-reader" not in saved  # nothing readable without the key
    z = archive(project)
    assert z.read("pay.md").endswith(b"Edited.\n")
    history = ph.parse(z.read(ph.history_member("pay.md")), "pay.md")  # the history, inside the encryption
    assert [e.version.note for e in history] == ["before the first change", "first"]
    assert "Edited." in c.post("/api/render", json={"path": DOC}).json()["html"]


def test_the_original_kept_in_the_project_folder_stays_encrypted(project):
    c = unlocked(project)
    src = c.post("/api/source", json={"path": DOC}).json()
    put(c, DOC, b"# Changed\n", src["sha256"])
    kept = (project / ".mdq-reader/versions" / SECRET / "original").read_bytes()
    assert kept == (SAMPLES / SECRET).read_bytes()


def test_a_wrong_key_never_opens_the_saved_package(project):
    c = unlocked(project)
    src = c.post("/api/source", json={"path": DOC}).json()
    put(c, DOC, b"# Changed\n", src["sha256"])
    with pytest.raises(KeyRejected):
        age_decrypt((project / SECRET).read_bytes(), passphrase="wrong")


def test_identity_packages_are_encrypted_to_that_identity_with_a_warning(project):
    c = unlocked(project, identity=IDENTITY)
    src = c.post("/api/source", json={"path": KEYED_DOC}).json()
    assert src["editable"] is True and "your identity only" in src["save_warning"]
    r = put(c, KEYED_DOC, (src["text"] + "\nMine.\n").encode(), src["sha256"])
    assert r.status_code == 200, r.text
    z = archive(project, "keyed.mdq.age", identities=IDS)
    assert z.read("document.md").endswith(b"Mine.\n")


def test_locked_it_is_read_only(project):
    c = client(project, None)
    before = (project / SECRET).read_bytes()
    r = put(c, DOC, b"# x\n", sha(before))
    assert r.status_code == 423 and r.json()["error"]["code"] == "MDQ_READER_LOCKED"
    assert (project / SECRET).read_bytes() == before


def test_locking_again_stops_saving(project):
    c = unlocked(project)
    src = c.post("/api/source", json={"path": DOC}).json()
    c.post("/api/lock", json={"path": SECRET})
    assert put(c, DOC, b"# x\n", src["sha256"]).status_code == 423


def test_drafts_of_an_encrypted_member_stay_in_memory(project):
    c = unlocked(project)
    src = c.post("/api/source", json={"path": DOC}).json()
    r = c.put("/api/draft", params={"path": DOC, "base": src["sha256"]}, content=b"secret words")
    assert r.status_code == 200, r.text
    assert c.get("/api/draft", params={"path": DOC}).json()["draft"]["text"] == "secret words"
    assert not (project / ".mdq-reader/drafts").exists()
    for f in project.rglob("*"):
        assert not f.is_file() or b"secret words" not in f.read_bytes()
    assert c.delete("/api/draft", params={"path": DOC}).json()["deleted"] is True


def test_live_preview_and_older_versions_of_an_encrypted_member(project):
    c = unlocked(project)
    src = c.post("/api/source", json={"path": DOC}).json()
    live = c.post("/api/render", json={"path": DOC, "drafts": {DOC: "# Preview only\n"}}).json()
    assert "Preview only" in live["html"]
    put(c, DOC, b"# Changed\n", src["sha256"])
    old = c.post("/api/render", json={"path": DOC, "version": "original"}).json()
    assert old["version"]["id"] == "original" and "Preview only" not in old["html"] and "Changed" not in old["html"]
    listed = c.get("/api/versions", params={"path": DOC}).json()
    assert listed["encrypted"] is True and [v["id"] for v in listed["versions"]] == ["v0001", "original"]


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_edit_an_encrypted_package_in_the_page(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, SECRET))
    p = w.page
    form = p.locator(".mdqr-unlock")
    form.locator(".passphrase").fill(PASS)
    form.get_by_role("button", name="Unlock").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Harbour cafe pay review")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    editor = p.locator("#mdqr-editor .cm-content")
    expect(editor).to_be_visible()
    expect(p.locator("#mdqr-edit-note")).not_to_contain_text("Read-only")
    editor.click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("\nAdded in the page.\n")
    expect(p.locator("#mdqr-document")).to_contain_text("Added in the page.")
    p.keyboard.press("ControlOrMeta+s")
    # decrypt, check, encrypt again and check (scrypt, about half a second each): slower than a plain save
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1", timeout=30_000)
    assert b"Added in the page." in archive(project).read("pay.md")
    assert w.errors == []
