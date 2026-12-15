"""R13.6 Files view, New document, New project: a Files icon (a page with a folded corner and a "+") in the
activity bar opens a pane that makes a new document (a name and a folder; it opens in the editor, ready to type)
and lists the documents changed lately. Cmd+Option+N (Ctrl+Alt+N) comes here from anywhere; the desktop app's
File > New Document… does the same. New project… (Cmd+Shift+N, desktop app) is in the pane too."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest

from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
INDEX = REPO / "src" / "mdq_reader" / "static" / "index.html"
FILES_ICON = "M14 3H6v18h12V7zM14 3v4h4M12 11v6M9 14h6"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "index.md").write_text("# Home\n")
    return tmp_path


def make(c, name, folder=""):
    return c.post("/api/documents", params={"name": name, "folder": folder})


# --- the icon ---------------------------------------------------------------------------------------------------

def icon(view: str) -> str:
    html = INDEX.read_text(encoding="utf-8")
    button = re.search(rf'<button[^>]*data-view="{view}".*?</button>', html, re.DOTALL)
    assert button, view
    return re.search(r'<path d="([^"]+)"', button.group(0)).group(1)


def test_files_is_a_page_with_a_folded_corner_and_a_plus():
    assert icon("files") == FILES_ICON
    assert len({icon("projects"), icon("explorer"), icon("files")}) == 3


# --- the API ----------------------------------------------------------------------------------------------------

def test_a_new_document_gets_mdq_and_a_title(project):
    c = client(project, "index.md")
    r = make(c, "Trip notes", "notes")
    assert r.status_code == 201 and r.json() == {"path": "notes/Trip notes.mdq"}
    text = (project / "notes/Trip notes.mdq").read_text()
    assert text == '---\ntitle: "Trip notes"\n---\n\n# Trip notes\n\n'
    page = c.post("/api/render", json={"path": "notes/Trip notes.mdq"}).json()
    assert page["diagnostics"] == [] and ">Trip notes</h1>" in page["html"]


def test_a_markdown_document_is_just_a_heading(project):
    r = make(client(project, "index.md"), "plain.md")
    assert r.json() == {"path": "plain.md"}
    assert (project / "plain.md").read_text() == "# plain\n\n"


def test_a_title_with_yaml_characters_stays_one_string(project):
    c = client(project, "index.md")
    path = make(c, "Plans #2 - 'draft'").json()["path"]
    page = c.post("/api/render", json={"path": path}).json()
    assert page["diagnostics"] == [] and "Plans #2 - 'draft'" in page["html"]


def test_a_colon_is_refused_since_mdq_cannot_open_it(project):
    r = make(client(project, "index.md"), "Q1: plans")
    assert r.status_code == 400 and "colon" in r.json()["error"]["message"]


def test_a_taken_name_is_refused_and_the_file_is_untouched(project):
    c = client(project, "index.md")
    r = make(c, "index.md")
    assert r.status_code == 409 and r.json()["error"]["code"] == "MDQ_READER_NAME_TAKEN"
    assert (project / "index.md").read_text() == "# Home\n"
    assert [p.name for p in project.iterdir() if p.name.startswith(".")] == []  # no temporary file left


@pytest.mark.parametrize("name", [".hidden", "a/b", "..", "a\\b", " ", "x\x01y"])
def test_bad_names_are_refused(project, name):
    r = make(client(project, "index.md"), name)
    assert r.status_code in (400, 422)
    assert sorted(p.name for p in project.iterdir()) == ["index.md", "notes"]


@pytest.mark.parametrize("folder", ["..", "../x", ".mdq-reader", "missing", "index.md", "report.mdq"])
def test_only_into_a_folder_of_the_project(project, folder):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", project / "report.mdq")
    r = make(client(project, "index.md"), "x", folder)
    assert r.status_code in (400, 404)
    assert not list(project.rglob("x.mdq")) and not (project.parent / "x.mdq").exists()


def test_not_through_a_link(project, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (project / "out").symlink_to(elsewhere, target_is_directory=True)
    assert make(client(project, "index.md"), "x", "out").status_code == 404
    assert list(elsewhere.iterdir()) == []


def test_recent_documents_are_newest_first(project):
    (project / "notes/old.md").write_text("# Old\n")
    (project / "notes/new.md").write_text("# New\n")
    os.utime(project / "notes/old.md", ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
    os.utime(project / "index.md", ns=(1_100_000_000_000_000_000, 1_100_000_000_000_000_000))
    os.utime(project / "notes/new.md", ns=(1_200_000_000_000_000_000, 1_200_000_000_000_000_000))
    docs = client(project, "index.md").get("/api/recent-documents").json()["documents"]
    assert [d["path"] for d in docs] == ["notes/new.md", "index.md", "notes/old.md"]
    assert docs[0]["changed"] == "2008-01-10T21:20:00Z"


# --- in a real browser --------------------------------------------------------------------------------------

def editor(page):
    return page.locator("#mdqr-editor .cm-content")


@pytest.mark.browser
def test_the_shortcut_makes_a_document_and_opens_it_for_editing(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.keyboard.press("ControlOrMeta+Alt+KeyN")
    expect(p.locator("#mdqr-pane-files")).to_be_visible()
    expect(p.locator("#mdqr-new-name")).to_be_focused()
    p.locator("#mdqr-new-folder").select_option("notes")
    p.keyboard.type("Trip notes")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-edit-path")).to_have_text("notes/Trip notes.mdq")
    expect(p.locator("#mdqr-document h1")).to_have_text("Trip notes")
    expect(editor(p)).to_be_focused()
    p.keyboard.type("Day one.")  # the cursor waits under the title
    expect(p.locator("#mdqr-document")).to_contain_text("Day one.")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "notes/Trip notes.mdq").read_text().endswith("# Trip notes\n\nDay one.")
    expect(p.locator("#mdqr-tree")).to_contain_text("Trip notes.mdq")
    assert w.errors == []


@pytest.mark.browser
def test_no_name_makes_untitled_then_untitled_2(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.locator('#mdqr-activity button[data-view="files"]').click()
    p.locator("#mdqr-new-create").click()
    expect(p.locator("#mdqr-edit-path")).to_have_text("Untitled.mdq")
    p.locator("#mdqr-new-create").click()
    expect(p.locator("#mdqr-edit-path")).to_have_text("Untitled 2.mdq")
    w.errors.clear()  # the browser logs the 409 for the taken "Untitled" itself
    assert (project / "Untitled.mdq").exists() and (project / "Untitled 2.mdq").exists()


@pytest.mark.browser
def test_a_taken_name_says_so(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.evaluate("window.dispatchEvent(new Event('mdqr-new-document'))")  # File > New Document… in the app
    expect(p.locator("#mdqr-new-name")).to_be_focused()
    p.keyboard.type("index.md")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-new-note")).to_contain_text("already a file called index.md")
    assert (project / "index.md").read_text() == "# Home\n"
    expect(p.locator("#mdqr-files-actions")).to_be_hidden()  # New project… is the desktop app's
    w.errors.clear()  # the 409 itself


@pytest.mark.browser
def test_documents_changed_lately_open_on_click(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "notes/later.md").write_text("# Later\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")
    p.locator('#mdqr-activity button[data-view="files"]').click()
    p.locator("#mdqr-recent-docs .project", has_text="later.md").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("Later")
    assert w.errors == []


# --- the desktop shell ------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def app() -> Path:
    from test_r7_3_shell import find_app
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


def make_in_shell(app: Path, path: Path) -> dict:
    import json
    import subprocess
    out = subprocess.run([str(app), "--new-document-check", str(path)], capture_output=True, text=True, check=True,
                         timeout=30).stdout
    return json.loads(out.strip().splitlines()[-1])


@pytest.mark.desktop
def test_the_shell_makes_the_same_document(app, tmp_path):
    made = make_in_shell(app, tmp_path / "Trip notes")
    assert made == {"ok": True, "path": str(tmp_path / "Trip notes.mdq"), "error": None}
    assert (tmp_path / "Trip notes.mdq").read_text() == '---\ntitle: "Trip notes"\n---\n\n# Trip notes\n\n'
    assert make_in_shell(app, tmp_path / "plain.md")["ok"]
    assert (tmp_path / "plain.md").read_text() == "# plain\n\n"


@pytest.mark.desktop
@pytest.mark.parametrize("name", ["taken.md", "Q1: plans", ".hidden"])
def test_the_shell_never_overwrites_and_refuses_bad_names(app, tmp_path, name):
    (tmp_path / "taken.md").write_text("keep me\n")
    made = make_in_shell(app, tmp_path / name)
    assert made["ok"] is False and made["error"]
    assert (tmp_path / "taken.md").read_text() == "keep me\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["taken.md"]


def test_the_menu_has_new_document_with_its_shortcut():
    lib = (REPO / "desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")
    assert '"new-document", "New Document…", true, Some("CmdOrCtrl+Alt+N")' in lib
    assert '"new-project", "New Project…", true, Some("CmdOrCtrl+Shift+N")' in lib
    assert '"new-window", "New Window", true, Some("CmdOrCtrl+N")' in lib
    start = (REPO / "desktop/ui/start.js").read_text(encoding="utf-8")
    assert 'invoke("start_new_document")' in start
