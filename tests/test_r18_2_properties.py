"""R18.2 Properties. The right pane's Properties tab (I) shows the front matter's title, author, date, language and
bibliography as fields, and every other key read-only. Unlocked, a field change is ONE key set or removed by mdq's
front-matter editor and put in the editor as one change (one undo step, saved with Cmd+S like any edit): the rest of
the file is kept byte for byte. "Edit as YAML…" opens the whole front matter in the side editor; YAML that mdq
refuses is never written."""
from __future__ import annotations

import pytest

DOC = """---
title: Notes   # the page title
author: Ana
custom:
  colour: teal
---
# Notes

Text.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def props(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/properties.js').then((m) => m[n](...a))", [name, list(args)])


def open_tab(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.keyboard.press("i")
    panel = p.locator("#mdqr-properties")
    expect(panel).to_be_visible()
    expect(panel.locator("input[name=title]")).to_have_value("Notes")
    return panel


def unlock(p):
    from playwright.sync_api import expect
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()


def save(p, project, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return (project / "index.md").read_text()


@pytest.mark.browser
def test_field_values(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    assert props(p, "fieldText", ["a", "b"], True) == "a, b"
    assert props(p, "fieldText", ["a", "b"], False) is None  # a list where text is expected: not a field's
    assert props(p, "fieldText", 3, False) is None
    assert props(p, "fieldValue", "  ", False, "x") is None  # empty = remove
    assert props(p, "fieldValue", "Ana, Bo", True, "Ana") == ["Ana", "Bo"]
    assert props(p, "fieldValue", "Ana", True, ["Ana", "Bo"]) == ["Ana"]  # a list stays a list
    assert props(p, "fieldValue", "Ana", True, None) == "Ana"
    assert props(p, "fieldValue", "a, b", False, None) == "a, b"  # commas in a title are text


@pytest.mark.browser
def test_locked_the_tab_only_shows(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    panel = open_tab(p)
    expect(p.locator("#mdqr-tab-properties")).to_have_attribute("aria-selected", "true")
    expect(panel.locator(".prop-locked")).to_be_visible()
    expect(panel.locator("input[name=title]")).to_have_attribute("readonly", "")
    expect(panel.locator("input[name=author]")).to_have_value("Ana")
    others = panel.get_by_role("table", name="Other keys")
    expect(others).to_contain_text("custom")
    expect(others).to_contain_text('{"colour":"teal"}')
    expect(panel.get_by_role("button", name="Edit as YAML…")).to_have_count(0)
    panel.get_by_role("button", name="Unlock (E)").click()
    expect(panel.locator(".prop-locked")).to_have_count(0)
    expect(panel.locator("input[name=title]")).not_to_have_attribute("readonly", "")
    assert w.errors == []


@pytest.mark.browser
def test_a_field_change_is_one_undo_step(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    panel = open_tab(p)
    unlock(p)
    title = panel.locator("input[name=title]")
    expect(title).not_to_have_attribute("readonly", "")
    title.fill("Field notes")
    title.press("Enter")
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")  # the page's heading is its own
    expect(p.locator("#mdqr-status")).to_contain_text("Title changed")
    text = save(p, project)
    assert text == DOC.replace("title: Notes   #", "title: Field notes   #")  # the comment is kept
    # one undo step brings the old title back
    p.locator("#mdqr-blocks").focus()
    p.keyboard.press("ControlOrMeta+z")
    assert save(p, project, 2) == DOC
    expect(title).to_have_value("Notes")
    assert w.errors == []


@pytest.mark.browser
def test_lists_added_and_removed_keys(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    panel = open_tab(p)
    unlock(p)
    author = panel.locator("input[name=author]")
    author.fill("Ana, Bo")
    author.press("Enter")
    expect(p.locator("#mdqr-status")).to_contain_text("Author changed")
    lang = panel.locator("input[name=lang]")
    lang.fill("en-GB")
    lang.press("Enter")
    expect(p.locator("#mdqr-status")).to_contain_text("Language changed")
    title = panel.locator("input[name=title]")
    title.fill("")
    title.press("Enter")
    expect(p.locator("#mdqr-status")).to_contain_text("Title removed")
    text = save(p, project)
    assert "title" not in text
    assert "author:\n- Ana\n- Bo\n" in text or "author:\n  - Ana\n  - Bo\n" in text or "author: [Ana, Bo]" in text
    assert "lang: en-GB" in text
    assert text.endswith("---\n# Notes\n\nText.\n")
    assert "custom:\n  colour: teal\n" in text
    assert w.errors == []


@pytest.mark.browser
def test_edit_as_yaml(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    panel = open_tab(p)
    unlock(p)
    panel.get_by_role("button", name="Edit as YAML…").click()
    side = p.get_by_role("dialog", name="Side editor")
    expect(side).to_have_attribute("data-kind", "yaml")
    source = side.get_by_role("textbox", name="Source")
    expect(source).to_have_value("title: Notes   # the page title\nauthor: Ana\ncustom:\n  colour: teal")
    source.fill("title: [unclosed")
    side.get_by_role("button", name="Done").click()
    expect(side.locator(".side-error")).to_be_visible()  # mdq refuses it: nothing written
    expect(side).to_be_visible()
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()
    source.fill("title: Notes\ndate: 2026-12-17")
    side.get_by_role("button", name="Done").click()
    expect(side).to_be_hidden()
    expect(panel.locator("input[name=date]")).to_have_value("2026-12-17")
    assert save(p, project) == "---\ntitle: Notes\ndate: 2026-12-17\n---\n# Notes\n\nText.\n"
    assert w.errors == []


@pytest.mark.browser
def test_a_document_without_front_matter_gets_one(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    (tmp_path / "plain.md").write_text("# Notes\n\nText.\n")
    w = open_page(serve(tmp_path, "plain.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.keyboard.press("i")
    panel = p.locator("#mdqr-properties")
    expect(panel.locator("input[name=title]")).to_have_value("")
    unlock(p)
    title = panel.locator("input[name=title]")
    expect(title).not_to_have_attribute("readonly", "")
    title.fill("Notes")
    title.press("Enter")
    expect(p.locator("#mdqr-status")).to_contain_text("Title changed")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert (tmp_path / "plain.md").read_text() == "---\ntitle: Notes\n---\n# Notes\n\nText.\n"
    assert w.errors == []
