"""R17.11 The split's right side is always the Rendered page (Victor): with MD native on the left, a highlight, a
callout or columns typed there still show on the right. MD native alone stays plain Markdown."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nSome ==plain== text here.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


@pytest.mark.browser
def test_md_native_on_the_left_rendered_on_the_right(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    doc = p.locator("#mdqr-document")
    expect(doc.locator("mark")).to_have_text("plain")
    p.locator('[data-pick="plain"]').click()  # MD native, alone: plain Markdown, no highlight
    expect(doc.locator("mark")).to_have_count(0)
    expect(doc.locator("p")).to_have_text("Some plain text here.")
    p.locator("#mdqr-lock").click()  # unlocked: MD native blocks on the left
    if p.locator("#mdqr-split").get_attribute("aria-pressed") != "true":
        p.locator("#mdqr-split").click()
    expect(doc.locator("mark")).to_have_text("plain")  # the right side is the Rendered page
    surface = p.locator("#mdqr-blocks")
    surface.locator(".kind-paragraph").click()
    p.keyboard.press("Enter")
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(t.value.length - 6, t.value.length - 1)")  # "here"
    box.press("ControlOrMeta+Shift+h")
    expect(doc.locator("mark")).to_have_count(2)  # the edit shows highlighted on the right, live
    box.press("Escape")
    p.locator("#mdqr-split").click()  # split off, then lock: MD native alone again
    p.locator("#mdqr-lock").click()
    expect(doc.locator("mark")).to_have_count(0)
    assert w.errors == []


@pytest.mark.browser
def test_a_locked_split_beside_the_source(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    doc = p.locator("#mdqr-document")
    expect(doc.locator("mark")).to_have_text("plain")
    p.locator('[data-pick="plain"]').click()
    expect(doc.locator("mark")).to_have_count(0)
    if p.locator("#mdqr-split").get_attribute("aria-pressed") == "true":
        p.locator("#mdqr-split").click()
    p.locator("#mdqr-split").click()  # locked, from MD native: the source opens beside the page
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(doc.locator("mark")).to_have_text("plain")  # beside the source: the Rendered page
    p.locator("#mdqr-split").click()  # the source alone
    p.locator('[data-pick="plain"]').click()  # MD native alone again: plain
    expect(doc).to_be_visible()
    expect(doc.locator("mark")).to_have_count(0)
    assert w.errors == []
