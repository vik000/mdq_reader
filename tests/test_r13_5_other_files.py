"""R13.5 Other files: the files a document reads (imports, data) open in the same editor, picked in the edit bar,
from the Source view (Edit) or from a problem link. Unsaved edits of each stay while the user moves between them,
and the preview uses all of them."""
from __future__ import annotations

import pytest


@pytest.fixture
def project(tmp_path):
    (tmp_path / "part.md").write_text("Part on disk.\n")
    (tmp_path / "index.md").write_text("# On disk\n\n![[part.md]]\n")
    return tmp_path


def editor(page):
    return page.locator("#mdqr-editor .cm-content")


def start(w):
    from playwright.sync_api import expect
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    p.get_by_role("button", name="Source").click()  # R15.1: Source unlocked edits the source
    p.locator("#mdqr-split").click()  # R15.1: the preview beside it (unlocking Rendered did that before)
    p.keyboard.press("e")
    expect(editor(p)).to_be_visible()
    return p


def type_at_end_of_first_line(p, text):
    editor(p).click()
    p.keyboard.press("ControlOrMeta+Home")
    p.keyboard.press("End")
    p.keyboard.type(text)


@pytest.mark.browser
def test_the_picker_lists_the_document_and_its_files(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = start(w)
    picker = p.locator("#mdqr-edit-file")
    expect(picker).to_be_visible()
    expect(picker.locator("option")).to_have_text(["index.md (document)", "part.md"])
    picker.select_option("part.md")
    expect(editor(p)).to_have_text("Part on disk.")
    type_at_end_of_first_line(p, " Typed")
    expect(p.locator("#mdqr-document")).to_contain_text("Part on disk. Typed")
    expect(picker.locator("option:checked")).to_have_text("● part.md")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (project / "part.md").read_text() == "Part on disk. Typed\n"
    assert (project / "index.md").read_text() == "# On disk\n\n![[part.md]]\n"
    assert w.errors == []


@pytest.mark.browser
def test_unsaved_edits_of_each_file_stay_and_are_all_previewed(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = start(w)
    picker = p.locator("#mdqr-edit-file")
    picker.select_option("part.md")
    expect(editor(p)).to_have_text("Part on disk.")
    type_at_end_of_first_line(p, " One")
    expect(p.locator("#mdqr-document")).to_contain_text("Part on disk. One")
    picker.select_option("index.md")
    expect(editor(p)).to_contain_text("# On disk")
    type_at_end_of_first_line(p, " two")
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk two")
    expect(p.locator("#mdqr-document")).to_contain_text("Part on disk. One")  # both unsaved edits
    expect(p).to_have_title("● index.md · MDQ Studio")
    picker.select_option("part.md")
    expect(editor(p)).to_have_text("Part on disk. One")  # back to it, no question asked
    expect(p.locator("#mdqr-edit-banner")).to_be_hidden()
    assert (project / "part.md").read_text() == "Part on disk.\n"  # nothing written
    assert w.errors == []


@pytest.mark.browser
def test_source_view_has_an_edit_button(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("On disk")
    p.keyboard.press("s")
    expect(p.locator("#mdqr-source")).to_be_visible()
    p.locator("#mdqr-source-edit").click()
    expect(editor(p)).to_contain_text("# On disk")
    expect(p.locator("#mdqr-source")).to_be_hidden()
    assert w.errors == []


@pytest.mark.browser
def test_a_problem_in_an_imported_file_opens_it_in_the_editor(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "part.md").write_text("Part on disk.\n\nHello {{nobody}}.\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-problems")).to_be_visible()
    p.keyboard.press("e")
    expect(editor(p)).to_contain_text("# On disk")
    p.locator("#mdqr-problem-list .where").first.click()
    expect(p.locator("#mdqr-edit-file")).to_have_value("part.md")
    expect(p.locator("#mdqr-editor .cm-activeLine")).to_have_text("Hello {{nobody}}.")
    expect(p.locator("#mdqr-editor .cm-lintRange-error")).to_have_count(1)
    assert w.errors == []
