"""R20.6 Move files and folders inside the project (drag in the Files tree, or "Move to…"). Before anything moves,
the server lists the links that would break: from other documents into what moves, and from moved documents to
the rest when they no longer lead there. The page warns; nothing is rewritten in the documents. A move never
replaces anything, and the reader's data (versions, drafts) follows."""
from __future__ import annotations

import hashlib

import pytest

from r5_helpers import client


@pytest.fixture
def project(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "notes/a.md").write_text("# A\n\nBack [home](../index.md), ![p](pic.png), [[../other/b.md]], "
                                         "[top](/index.md)\n")
    (tmp_path / "notes/pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (tmp_path / "index.md").write_text("# Home\n\nSee [[notes/a.md]].\n")
    (tmp_path / "other/b.md").write_text("# B\n")
    return tmp_path


def check(c, path, folder=None):
    links = c.post("/api/files/move-check", json={"path": path, "folder": folder}).json()["links"]
    return sorted((x["document"], x["written"]) for x in links)


def test_links_across_the_edge_are_listed(project):
    c = client(project, "index.md")
    assert check(c, "notes/a.md") == [("index.md", "notes/a.md"), ("notes/a.md", "../index.md"),
                                      ("notes/a.md", "../other/b.md"), ("notes/a.md", "pic.png")]
    # moving the whole folder: the picture goes along; links written from the top (/index.md) never break
    assert check(c, "notes") == [("index.md", "notes/a.md"), ("notes/a.md", "../index.md"),
                                 ("notes/a.md", "../other/b.md")]


def test_links_that_still_lead_there_from_the_new_place_are_left_out(project):
    c = client(project, "index.md")
    # other/ is as deep as notes/: ../index.md and ../other/b.md still work; the picture stays behind
    assert check(c, "notes/a.md", "other") == [("index.md", "notes/a.md"), ("notes/a.md", "pic.png")]


def test_the_check_writes_nothing(project):
    before = {p: p.stat().st_mtime_ns for p in project.rglob("*")}
    check(client(project, "index.md"), "notes")
    assert {p: p.stat().st_mtime_ns for p in project.rglob("*") if ".mdq-reader" not in p.parts} == before


def test_move_a_file_and_its_versions(project):
    c = client(project, "index.md")
    c.put("/api/file", params={"path": "other/b.md", "base": hashlib.sha256(b"# B\n").hexdigest()}, content=b"# B2\n")
    r = c.post("/api/files/move", json={"path": "other/b.md", "folder": "notes"})
    assert r.status_code == 200 and r.json()["path"] == "notes/b.md"
    assert (project / "notes/b.md").read_text() == "# B2\n" and not (project / "other/b.md").exists()
    assert len(c.get("/api/versions", params={"path": "notes/b.md"}).json()["versions"]) == 2


def test_move_a_folder_to_the_top_and_into_another(project):
    c = client(project, "index.md")
    assert c.post("/api/files/move", json={"path": "other", "folder": "notes"}).json()["path"] == "notes/other"
    assert c.post("/api/files/move", json={"path": "notes/other", "folder": ""}).json()["path"] == "other"
    assert (project / "other/b.md").exists()


def test_refused_moves_change_nothing(project):
    c = client(project, "index.md")
    (project / "other/a.md").write_text("# Other A\n")
    r = c.post("/api/files/move", json={"path": "notes/a.md", "folder": "other"})
    assert r.status_code == 409 and (project / "notes/a.md").exists() and (project / "other/a.md").read_text() == "# Other A\n"
    assert c.post("/api/files/move", json={"path": "notes", "folder": "notes"}).status_code == 400  # into itself
    (project / "notes/deep").mkdir()
    assert c.post("/api/files/move", json={"path": "notes", "folder": "notes/deep"}).status_code == 400
    assert c.post("/api/files/move", json={"path": "notes/a.md", "folder": ".mdq-reader"}).status_code in (400, 404)
    assert c.post("/api/files/move", json={"path": "notes/a.md", "folder": "../x"}).status_code in (400, 404)
    assert c.post("/api/files/move", json={"path": "index.md", "folder": "notes/a.md"}).status_code == 404  # a file
    assert (project / "notes/a.md").exists() and (project / "index.md").exists()


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_drag_a_file_onto_a_folder_warns_then_moves(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.locator("#mdqr-tree li[data-path='notes/a.md'] .file").drag_to(p.locator("#mdqr-tree li.dir[data-path=other] summary"))
    panel = p.get_by_role("alertdialog", name="Links would break")
    expect(panel).to_contain_text("breaks 2 links")
    expect(panel).to_contain_text("index.md: notes/a.md")
    panel.get_by_role("button", name="Cancel").click()
    expect(panel).to_have_count(0)
    assert (project / "notes/a.md").exists()
    p.locator("#mdqr-tree li[data-path='notes/a.md'] .file").drag_to(p.locator("#mdqr-tree li.dir[data-path=other] summary"))
    p.get_by_role("alertdialog").get_by_role("button", name="Move anyway").click()
    expect(p.locator("#mdqr-tree li[data-path='other/a.md']")).to_be_visible()
    expect(p.locator("#mdqr-new-note")).to_have_text("Moved to other/a.md")
    assert (project / "other/a.md").exists() and not (project / "notes/a.md").exists()
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_move_to_from_the_menu_without_breaks(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "other/b.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("B")
    (project / "notes/a.md").write_text("# A\n")  # nothing links to b.md now
    p.locator("#mdqr-tree li[data-path='other/b.md'] .file").click(button="right")
    p.get_by_role("menuitem", name="Move to…").click()
    menu = p.get_by_role("menu", name="Move b.md to")
    expect(menu.get_by_role("menuitem")).to_have_count(2)  # the top and notes; not other/, where it is
    menu.get_by_role("menuitem", name="notes", exact=True).click()
    expect(p.locator("#mdqr-new-note")).to_have_text("Moved to notes/b.md")
    expect(p.locator("#mdqr-path")).to_contain_text("notes/b.md")  # the open document followed
    expect(p.get_by_role("alertdialog")).to_have_count(0)
    assert (project / "notes/b.md").exists()
    assert w.errors == []
