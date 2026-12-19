"""R20.5 Rename and Duplicate in the Files tree (right-click, or F2 to rename). A rename never replaces anything; the
file's versions, draft and recorded values follow it. A duplicate is "name copy" (numbered if taken) and starts
without versions. Hidden files, package members and paths through symbolic links are never changed."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes/a.md").write_text("# A\n")
    (tmp_path / "index.md").write_text("# Home\n\nSee [[notes/a.md]].\n")
    return tmp_path


def rename(c, path, name):
    return c.post("/api/files/rename", json={"path": path, "name": name})


def save(c, path, text, base_text):
    import hashlib
    return c.put("/api/file", params={"path": path, "base": hashlib.sha256(base_text.encode()).hexdigest()},
                 content=text.encode())


def test_rename_a_file_and_its_versions_follow(project):
    c = client(project, "index.md")
    assert save(c, "notes/a.md", "# A\n\nmore\n", "# A\n").status_code == 200
    r = rename(c, "notes/a.md", "b.md")
    assert r.status_code == 200 and r.json() == {"path": "notes/b.md", "kind": "file", "history_kept": True}
    assert not (project / "notes/a.md").exists() and (project / "notes/b.md").read_text() == "# A\n\nmore\n"
    history = c.get("/api/versions", params={"path": "notes/b.md"}).json()
    assert len(history["versions"]) >= 2  # the original and version 1 came along
    assert not (project / ".mdq-reader/versions/notes/a.md").exists()


def test_rename_a_folder_carries_everything_inside(project):
    c = client(project, "index.md")
    save(c, "notes/a.md", "# A2\n", "# A\n")
    r = rename(c, "notes", "Notes 2026")
    assert r.json()["path"] == "Notes 2026" and r.json()["kind"] == "dir"
    assert (project / "Notes 2026/a.md").read_text() == "# A2\n"
    assert (project / ".mdq-reader/versions/Notes 2026/a.md").is_dir()


def test_a_taken_name_is_refused_and_nothing_changes(project):
    (project / "notes/b.md").write_text("# B\n")
    r = rename(client(project, "index.md"), "notes/a.md", "b.md")
    assert r.status_code == 409 and r.json()["error"]["code"] == "MDQ_READER_NAME_TAKEN"
    assert (project / "notes/a.md").read_text() == "# A\n" and (project / "notes/b.md").read_text() == "# B\n"
    assert rename(client(project, "index.md"), "notes", "index.md").status_code == 409


def test_a_change_of_case_only(project):
    r = rename(client(project, "index.md"), "notes/a.md", "A.md")
    assert r.status_code == 200 and r.json()["path"] == "notes/A.md"
    assert [p.name for p in (project / "notes").iterdir()] == ["A.md"]


@pytest.mark.parametrize("path, name", [
    ("notes/a.md", ".hidden"), ("notes/a.md", "x/y.md"), ("notes/a.md", ""), ("notes/a.md", "c:d.md"),
    (".mdq-reader", "x"), ("../outside", "x"), ("/etc/passwd", "x"), ("missing.md", "x.md"),
])
def test_bad_renames_are_refused(project, path, name):
    (project / ".mdq-reader").mkdir(exist_ok=True)
    r = rename(client(project, "index.md"), path, name)
    assert r.status_code in (400, 403, 404, 422), r.json()
    assert (project / "notes/a.md").exists()


def test_package_members_and_links_are_not_renamed(project, tmp_path_factory):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", project / "report.mdq")
    c = client(project, "index.md")
    assert rename(c, "report.mdq/document.md", "x.md").status_code == 403
    outside = tmp_path_factory.mktemp("outside")
    (outside / "f.md").write_text("x")
    (project / "link").symlink_to(outside)
    assert rename(c, "link/f.md", "g.md").status_code == 403
    assert rename(c, "link", "l2").status_code == 403
    assert (outside / "f.md").exists()
    assert rename(c, "report.mdq", "Report 2026.mdq").json()["path"] == "Report 2026.mdq"  # a package, whole


def test_a_draft_follows_the_file(project):
    c = client(project, "index.md")
    import hashlib
    base = hashlib.sha256(b"# A\n").hexdigest()
    r = c.put("/api/draft", params={"path": "notes/a.md", "base": base}, content=b"# A draft\n")
    assert r.status_code in (200, 201, 204)
    rename(c, "notes/a.md", "b.md")
    assert c.get("/api/draft", params={"path": "notes/b.md"}).json()["draft"]["text"] == "# A draft\n"


def test_duplicate_a_file_and_a_folder(project):
    c = client(project, "index.md")
    r = c.post("/api/files/duplicate", json={"path": "notes/a.md"})
    assert r.status_code == 201 and r.json()["path"] == "notes/a copy.md"
    assert c.post("/api/files/duplicate", json={"path": "notes/a.md"}).json()["path"] == "notes/a copy 2.md"
    assert (project / "notes/a copy.md").read_text() == "# A\n"
    r = c.post("/api/files/duplicate", json={"path": "notes"})
    assert r.json() == {"path": "notes copy", "kind": "dir", "history_kept": True}
    assert sorted(p.name for p in (project / "notes copy").iterdir()) == ["a copy 2.md", "a copy.md", "a.md"]


def test_duplicate_leaves_symbolic_links_out(project, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.md").write_text("secret")
    (project / "notes/escape").symlink_to(outside)
    client(project, "index.md").post("/api/files/duplicate", json={"path": "notes"})
    assert not (project / "notes copy/escape").exists()


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_rename_the_open_document_from_the_menu(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "notes/a.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("A")
    p.locator("#mdqr-tree li[data-path='notes/a.md'] .file").click(button="right")
    menu = p.get_by_role("menu", name="notes/a.md")
    expect(menu.get_by_role("menuitem").nth(0)).to_have_text("RenameF2")
    expect(menu.get_by_role("menuitem").nth(1)).to_have_text("Duplicate")
    menu.get_by_role("menuitem", name="Rename").click()
    box = p.locator("#mdqr-tree input.rename")
    expect(box).to_be_focused()
    assert box.evaluate("b => b.value.slice(b.selectionStart, b.selectionEnd)") == "a"  # the name, not ".md"
    p.keyboard.type("Alpha")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-tree li[data-path='notes/Alpha.md']")).to_be_visible()
    expect(p.locator("#mdqr-path")).to_contain_text("notes/Alpha.md")
    expect(p.locator("#mdqr-document h1")).to_have_text("A")
    assert (project / "notes/Alpha.md").exists()
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_f2_escape_and_duplicate(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.locator("#mdqr-tree li[data-path='index.md'] .file").focus()
    p.keyboard.press("F2")
    expect(p.locator("#mdqr-tree input.rename")).to_be_focused()
    p.keyboard.type("nope")
    p.keyboard.press("Escape")
    expect(p.locator("#mdqr-tree input.rename")).to_have_count(0)
    assert (project / "index.md").exists()
    p.locator("#mdqr-tree li.dir[data-path=notes] summary").click(button="right")
    p.get_by_role("menu", name="notes").get_by_role("menuitem", name="Duplicate").click()
    expect(p.locator("#mdqr-tree li.dir[data-path='notes copy']")).to_be_visible()
    expect(p.locator("#mdqr-new-note")).to_have_text("Made notes copy")
    assert w.errors == []
