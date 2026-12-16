"""R14.5 Encrypt the history of a plain package: every history member moves into one encrypted member,
`.mdq-reader/history.age` (age, passphrase), with its own passphrase kept in the server's memory only. The document
stays readable by anyone (and by mdq); the history needs the passphrase. Saving with a locked history is refused
until it is unlocked; Lock forgets the passphrase; Share without history leaves it out."""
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
REPORT = REPO / "samples" / "10-packages" / "report.mdq"
DOC = "report.mdq/document.md"
KEY = "tide table"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def members(project) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO((project / "report.mdq").read_bytes())) as z:
        return {n: z.read(n) for n in z.namelist()}


@pytest.fixture
def project(tmp_path):
    shutil.copy(REPORT, tmp_path / "report.mdq")
    return tmp_path


def save(c, project, line):
    text = c.post("/api/source", json={"path": DOC}).json()["text"]
    return c.put("/api/file", params={"path": DOC, "base": sha((project / "report.mdq").read_bytes())},
                 content=(text + line).encode())


def encrypt(c, project, passphrase=KEY):
    base = sha((project / "report.mdq").read_bytes())
    return c.post("/api/packages/history/encrypt", json={"path": DOC, "passphrase": passphrase, "base": base})


@pytest.fixture
def sealed(project):
    c = client(project, None)
    assert save(c, project, "\nSecret draft.\n").status_code == 200
    r = encrypt(c, project)
    assert r.status_code == 200, r.text
    assert r.json()["members"] == 1
    return c


def test_the_history_becomes_one_encrypted_member(project, sealed):
    inside = members(project)
    assert ph.SEALED in inside and not [n for n in inside if n.startswith(ph.HISTORY_DIR)]
    assert b"Secret draft" in inside["document.md"]  # the document itself stays readable
    assert inside[ph.SEALED].startswith(b"age-encryption.org/v1")
    with pytest.raises(KeyRejected):
        age_decrypt(inside[ph.SEALED], passphrase="wrong")
    histories = ph.open_sealed(inside[ph.SEALED], KEY)
    assert [e.version.id for e in ph.parse(histories["document.md"], "document.md")] == ["original", "v0001"]
    assert "Secret draft." in sealed.post("/api/render", json={"path": DOC}).json()["html"]


def test_saving_keeps_it_encrypted(project, sealed):
    assert save(sealed, project, "Second.\n").status_code == 200
    inside = members(project)
    assert not [n for n in inside if n.startswith(ph.HISTORY_DIR)]
    history = ph.parse(ph.open_sealed(inside[ph.SEALED], KEY)["document.md"], "document.md")
    assert [e.version.id for e in history] == ["original", "v0001", "v0002"]
    listed = sealed.get("/api/versions", params={"path": DOC}).json()
    assert listed["sealed"] is True and listed["history_locked"] is False
    assert [v["id"] for v in listed["versions"]] == ["v0002", "v0001", "original"]


def test_a_new_session_must_unlock_the_history(project, sealed):
    c = client(project, None)  # a new server: the passphrase is gone
    listed = c.get("/api/versions", params={"path": DOC}).json()
    assert listed["sealed"] is True and listed["history_locked"] is True and listed["versions"] == []
    r = save(c, project, "More.\n")
    assert r.status_code == 423 and r.json()["error"]["code"] == "MDQ_READER_HISTORY_LOCKED"
    assert c.post("/api/render", json={"path": DOC}).json()["html"]  # the document is not locked
    bad = c.post("/api/packages/history/unlock", json={"path": DOC, "passphrase": "wrong"})
    assert bad.status_code == 403
    ok = c.post("/api/packages/history/unlock", json={"path": DOC, "passphrase": KEY})
    assert ok.json() == {"path": "report.mdq", "unlocked": True}
    assert save(c, project, "More.\n").status_code == 200
    assert c.post("/api/versions/compare", json={"path": DOC, "a": "original", "b": "current"}).json()["files"]


def test_lock_forgets_the_history_passphrase(project, sealed):
    assert sealed.post("/api/lock", json={"path": "report.mdq"}).json()["locked"] is True
    assert sealed.get("/api/versions", params={"path": DOC}).json()["history_locked"] is True


def test_share_without_history_leaves_it_out(project, sealed):
    r = sealed.post("/api/packages/share", json={"path": DOC}).json()
    with zipfile.ZipFile(project / r["path"]) as z:
        assert not [n for n in z.namelist() if n.startswith(".mdq-reader/")]


def test_refusals(project, sealed):
    assert encrypt(sealed, project).status_code == 409  # already encrypted
    stale = sealed.post("/api/packages/history/encrypt", json={"path": DOC, "passphrase": KEY, "base": "0" * 64})
    assert stale.status_code == 409
    shutil.copy(REPORT.parent / "secret.mdq.age", project / "secret.mdq.age")
    whole = sealed.post("/api/packages/history/encrypt", json={
        "path": "secret.mdq.age", "passphrase": KEY, "base": sha((project / "secret.mdq.age").read_bytes())})
    assert whole.status_code == 400 and "encrypted as a whole" in whole.json()["error"]["message"]
    assert sealed.post("/api/packages/history/encrypt", json={"path": DOC, "passphrase": ""}).status_code == 422
    (project / "note.md").write_text("# n\n")
    assert sealed.post("/api/packages/history/unlock", json={"path": "note.md", "passphrase": KEY}).status_code == 404


def test_the_passphrase_is_never_echoed(project):
    c = client(project, None)
    r = c.post("/api/packages/history/encrypt", json={"path": DOC, "passphrase": "x" * 5000, "base": "0" * 64})
    assert r.status_code == 422 and "xxxx" not in r.text


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_encrypt_and_unlock_the_history_in_the_page(serve, open_page, project):
    from playwright.sync_api import expect
    c = client(project, None)
    save(c, project, "\nSecret draft.\n")
    w = open_page(serve(project, "report.mdq"))
    p = w.page
    expect(p.locator("#mdqr-document")).to_contain_text("Secret draft.")
    p.keyboard.press("v")
    panel = p.locator("#mdqr-versions")
    panel.get_by_role("button", name="Encrypt history…").click()
    form = panel.locator("form.history-key")
    form.locator(".passphrase").fill(KEY)
    form.locator(".again").fill("not the same")
    form.get_by_role("button", name="Encrypt history").click()
    expect(form.locator(".history-key-note")).to_have_text("The two passphrases are not the same.")
    form.locator(".passphrase").fill(KEY)
    form.locator(".again").fill(KEY)
    form.get_by_role("button", name="Encrypt history").click()
    expect(panel).to_contain_text("History encrypted.")
    expect(panel).to_contain_text("The history is encrypted with its own passphrase.")
    assert ph.SEALED in members(project)
    # a new session (another server) must unlock it; the page kept no copy of the passphrase
    c2 = client(project, None)
    assert c2.get("/api/versions", params={"path": DOC}).json()["history_locked"] is True
    assert KEY not in p.evaluate("() => JSON.stringify(sessionStorage) + JSON.stringify(localStorage)")
    assert w.errors == [] and w.dialogs == []
