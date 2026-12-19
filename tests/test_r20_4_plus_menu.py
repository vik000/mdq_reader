"""R20.4 The Files pane's + menu: New page, New folder, New package and Import files…, named in place in the tree
(it replaces R13.6's Files view). New items go into the folder last clicked, or the current document's folder.
A typed folder name that is taken is refused, like a document name; nothing is ever overwritten."""
from __future__ import annotations

import io
import zipfile

import pytest

from r5_helpers import client


@pytest.fixture
def project(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "index.md").write_text("# Home\n")
    return tmp_path


# --- the API ----------------------------------------------------------------------------------------------------

def test_new_folder_refuses_a_taken_name(project):
    c = client(project, "index.md")
    r = c.post("/api/folders", params={"name": "Plans", "folder": "notes", "exact": "true"})
    assert r.status_code == 201 and r.json()["path"] == "notes/Plans" and (project / "notes/Plans").is_dir()
    r = c.post("/api/folders", params={"name": "Plans", "folder": "notes", "exact": "true"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "MDQ_READER_NAME_TAKEN"
    r = c.post("/api/folders", params={"name": "index.md", "exact": "true"})
    assert r.status_code == 409 and (project / "index.md").read_text() == "# Home\n"  # a file is not replaced
    # a dropped folder (R9.5) still gets a number
    assert c.post("/api/folders", params={"name": "Plans", "folder": "notes"}).json()["path"] == "notes/Plans 2"


@pytest.mark.parametrize("name", ["", ".hidden", "a/b", ".."])
def test_new_folder_refuses_bad_names(project, name):
    r = client(project, "index.md").post("/api/folders", params={"name": name, "exact": "true"})
    assert r.status_code in (400, 422)


def test_new_package_is_a_package_mdq_opens(project):
    c = client(project, "index.md")
    r = c.post("/api/documents", params={"name": "Budget", "folder": "notes", "kind": "package"})
    assert r.status_code == 201 and r.json() == {"path": "notes/Budget.mdq"}
    with zipfile.ZipFile(io.BytesIO((project / "notes/Budget.mdq").read_bytes())) as z:
        assert {"manifest.yaml", "document.md"} <= set(z.namelist())
        assert b"# Budget" in z.read("document.md")
    page = c.post("/api/render", json={"path": "notes/Budget.mdq"}).json()
    assert page["diagnostics"] == [] and ">Budget</h1>" in page["html"]
    info = c.post("/api/package", json={"path": "notes/Budget.mdq"}).json()
    assert "document.md" in str(info)


def test_new_package_keeps_mdq_and_never_overwrites(project):
    c = client(project, "index.md")
    assert c.post("/api/documents", params={"name": "plan.md", "kind": "package"}).json()["path"] == "plan.md.mdq"
    (project / "taken.mdq").write_text("# Mine\n")
    r = c.post("/api/documents", params={"name": "taken", "kind": "package"})
    assert r.status_code == 409 and (project / "taken.mdq").read_text() == "# Mine\n"
    assert c.post("/api/documents", params={"name": "x", "kind": "zip"}).status_code == 400


# --- in a real browser --------------------------------------------------------------------------------------

def menu_pick(p, label):
    p.locator("#mdqr-plus").click()
    p.get_by_role("menu", name="New").get_by_role("menuitem", name=label).click()


@pytest.mark.browser
def test_the_menu_lists_the_four_actions_and_the_target(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.locator("#mdqr-tree li.dir[data-path=notes] summary").click()
    p.locator("#mdqr-plus").click()
    menu = p.get_by_role("menu", name="New")
    expect(menu.get_by_role("menuitem")).to_have_text(["New page", "New folder", "New package", "Import files…"])
    expect(menu).to_contain_text("In notes")
    p.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_new_folder_then_a_page_inside_it(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    menu_pick(p, "New folder")
    box = p.locator("#mdqr-tree > li.new-entry input")  # at the top: no folder clicked, index.md is at the top
    expect(box).to_be_focused()
    p.keyboard.type("Trips")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-tree li.dir[data-path=Trips]")).to_be_visible()
    assert (project / "Trips").is_dir()
    menu_pick(p, "New page")  # the new folder is where new items go now
    expect(p.locator("#mdqr-tree li.dir[data-path=Trips] li.new-entry input")).to_be_focused()
    p.keyboard.type("Rome")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-edit-path")).to_have_text("Trips/Rome.mdq")
    assert (project / "Trips/Rome.mdq").exists()
    assert w.errors == []


@pytest.mark.browser
def test_escape_cancels_and_a_taken_folder_says_so(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    menu_pick(p, "New folder")
    p.keyboard.type("Nope")
    p.keyboard.press("Escape")
    expect(p.locator("#mdqr-tree li.new-entry")).to_have_count(0)
    assert not (project / "Nope").exists()
    menu_pick(p, "New folder")
    p.keyboard.type("notes")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-new-note")).to_contain_text("already something called notes")
    expect(p.locator("#mdqr-tree li.new-entry input")).to_be_focused()  # the box stays to fix the name
    w.errors.clear()  # the 409 itself


@pytest.mark.browser
def test_new_package_opens(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    menu_pick(p, "New package")
    p.keyboard.type("Budget")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-document h1")).to_have_text("Budget")
    expect(p.locator("#mdqr-tree li.package[data-path='Budget.mdq']")).to_be_visible()
    assert zipfile.is_zipfile(project / "Budget.mdq")
    assert w.errors == []


@pytest.mark.browser
def test_import_files_copies_into_the_target(serve, open_page, project, tmp_path_factory):
    from playwright.sync_api import expect
    outside = tmp_path_factory.mktemp("outside")
    (outside / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (outside / "index.md").write_text("# Other home\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.locator("#mdqr-tree li.dir[data-path=notes] summary").click()
    p.locator("#mdqr-import-files").set_input_files([outside / "photo.png", outside / "index.md"])
    expect(p.locator("#mdqr-new-note")).to_contain_text("Copied 2 files into notes")
    assert (project / "notes/photo.png").exists() and (project / "notes/index.md").exists()
    p.locator("#mdqr-tree li[data-path='index.md'] .file").click()  # back to the top: the target follows
    p.locator("#mdqr-import-files").set_input_files([outside / "index.md"])
    expect(p.locator("#mdqr-new-note")).to_contain_text("1 renamed because the name was taken")
    assert (project / "index.md").read_text() == "# Home\n" and (project / "index 2.md").exists()
    assert w.errors == []
