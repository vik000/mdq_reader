"""R13.2 Live preview and problems: 300 ms after typing stops, the editor's unsaved text is compiled instead of the
file (`drafts` in /api/render) and the preview and problems update; nothing is written. A text that does not
compile keeps the last good preview, faded and marked, and its problems are underlined in the editor."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "part.md").write_text("Part on disk.\n")
    (tmp_path / "index.md").write_text("# On disk\n\n![[part.md]]\n")
    return tmp_path


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_a_draft_is_compiled_instead_of_the_file(project):
    before = snapshot(project)
    r = client(project, "index.md").post("/api/render", json={
        "path": "index.md", "drafts": {"index.md": "# Typed\n\n![[part.md]]\n"}}).json()
    assert "Typed" in r["html"] and "Part on disk." in r["html"] and "On disk" not in r["html"]
    assert snapshot(project) == before  # nothing is written


def test_a_draft_can_stand_in_for_an_imported_file(project):
    r = client(project, "index.md").post("/api/render", json={
        "path": "index.md", "drafts": {"./part.md": "Part being typed.\n"}}).json()
    assert "Part being typed." in r["html"] and "On disk" in r["html"]


def test_a_draft_that_does_not_compile_says_where(project):
    r = client(project, "index.md").post("/api/render", json={
        "path": "index.md", "drafts": {"index.md": "# Title\n\nHello {{nobody}}.\n"}}).json()
    assert r["html"] == ""
    d = r["diagnostics"][0]
    assert d["path"] == "index.md" and d["line"] == 3 and d["severity"] == "error"


@pytest.mark.parametrize("name", ["../index.md", "/etc/hosts", ".mdq-reader/x.md", "a/../../b.md", "a\\b.md"])
def test_a_draft_cannot_stand_in_outside_the_project(project, name):
    r = client(project, "index.md").post("/api/render", json={"path": "index.md", "drafts": {name: "x"}}).json()
    assert r["html"] == "" and r["diagnostics"][0]["code"] == "MDQ_READER_BAD_DRAFT"


def test_drafts_are_bounded(project):
    c = client(project, "index.md")
    many = {f"f{i}.md": "x" for i in range(21)}
    assert c.post("/api/render", json={"path": "index.md", "drafts": many}).status_code == 422


def test_a_package_document_has_a_live_preview_since_r13_7(tmp_path):
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", tmp_path / "report.mdq")
    c = client(tmp_path, None)
    doc = c.post("/api/render", json={"path": "report.mdq"}).json()["path"]
    before = (tmp_path / "report.mdq").read_bytes()
    r = c.post("/api/render", json={"path": doc, "drafts": {doc: "# Typed in a package\n"}}).json()
    assert r["diagnostics"] == [] and "Typed in a package" in r["html"]
    assert (tmp_path / "report.mdq").read_bytes() == before  # nothing written


# --- in a real browser --------------------------------------------------------------------------------------

def editor(page):
    return page.locator("#mdqr-editor .cm-content")


def open_editor(w):
    from playwright.sync_api import expect
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    editor(p).click()
    return p


@pytest.mark.browser
def test_typing_updates_the_preview_without_writing(serve, open_page, project):
    from playwright.sync_api import expect
    before = snapshot(project)
    p = open_editor(open_page(serve(project, "index.md")))
    p.keyboard.press("ControlOrMeta+Home")
    p.keyboard.press("End")
    p.keyboard.type(" and typed")
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk and typed")
    expect(p.locator("#mdqr-document")).to_contain_text("Part on disk.")
    assert snapshot(project) == before


@pytest.mark.browser
def test_a_problem_keeps_the_last_preview_and_is_underlined(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = open_editor(w)
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("\nHello {{nobody}}.")
    expect(p.locator("#mdqr-problems")).to_be_visible()
    expect(p.locator("#mdqr-problem-list")).to_contain_text("nobody")
    expect(p.locator("#mdqr-document")).to_have_class("document stale")
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")  # the last good preview stays
    expect(p.locator("#mdqr-editor .cm-lintRange-error")).to_have_count(1)
    for _ in range(len("{{nobody}}.")):
        p.keyboard.press("Backspace")
    p.keyboard.type("you.")
    expect(p.locator("#mdqr-problems")).to_be_hidden()
    expect(p.locator("#mdqr-document")).to_have_class("document")
    expect(p.locator("#mdqr-document")).to_contain_text("Hello you.")
    expect(p.locator("#mdqr-editor .cm-lintRange-error")).to_have_count(0)
    assert w.errors == []


@pytest.mark.browser
def test_done_shows_the_file_again(serve, open_page, project):
    from playwright.sync_api import expect
    p = open_editor(open_page(serve(project, "index.md")))
    p.keyboard.press("ControlOrMeta+Home")
    p.keyboard.press("End")
    p.keyboard.type(" unsaved")
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk unsaved")
    p.locator("#mdqr-edit-close").click()
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")


@pytest.mark.browser
def test_a_problem_link_goes_to_the_place_in_the_editor(serve, open_page, project):
    from playwright.sync_api import expect
    p = open_editor(open_page(serve(project, "index.md")))
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("\nHello {{nobody}}.")
    expect(p.locator("#mdqr-problem-list .where")).to_have_text("index.md:5:7")
    p.keyboard.press("ControlOrMeta+Home")
    p.locator("#mdqr-problem-list .where").click()
    expect(p.locator("#mdqr-edit")).to_be_visible()  # stays in the editor (not the source view)
    expect(p.locator("#mdqr-editor .cm-activeLine")).to_have_text("Hello {{nobody}}.")
