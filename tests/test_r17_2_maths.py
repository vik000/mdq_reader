"""R17.2 Maths. `/maths` (or `/math`) and `$$` typed alone in a text box open the side editor on a new display formula;
template buttons put common TeX at the cursor; the preview is KaTeX (the page's own). A broken formula shows
KaTeX's message and is still written as text (the document shows it in red, as before). `$x$` in the text box's
toolbar makes inline maths."""
from __future__ import annotations

import re

import mdq
import pytest

DOC = """# Notes

Some text.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def save(p, project, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return (project / "index.md").read_text()


def new_text_block(surface):
    block = surface.locator(".kind-paragraph", has_text="Some text.")
    block.hover()
    block.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    return surface.locator("textarea.block-input")


@pytest.mark.browser
def test_every_template_typesets_and_compiles(serve, open_page, project, tmp_path):
    w = open_page(serve(project, "index.md"))
    p = w.page
    templates = p.evaluate("import('/static/blocks.js').then((m) => m.MATHS_TEMPLATES.map((t) => t.text))")
    assert len(templates) >= 8
    for text in templates:
        tex = text.replace("§", "x")
        problem = p.evaluate("""(tex) => import('/static/rich.js').then(async (m) => {
            const el = document.createElement('div'); document.body.append(el);
            const problem = await m.previewMaths(tex, el); el.remove(); return problem; })""", tex)
        assert problem is None, (tex, problem)
        # and the library takes it as display maths
        doc = tmp_path / "t.md"
        doc.write_text(f"$$\n{tex}\n$$\n")
        assert "$$" in mdq.compile("t.md", mdq.DirectoryFS(tmp_path), profile="rich").markdown
    assert w.errors == []


@pytest.mark.browser
def test_slash_maths_with_a_template(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    new_text_block(surface).type("/math")
    surface.get_by_role("option", name="Maths").click()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel).to_have_attribute("data-kind", "maths")
    source = panel.get_by_role("textbox", name="Source")
    source.type("y = ")
    panel.get_by_role("button", name="Fraction").click()
    expect(source).to_have_value("y = \\frac{}{b}")
    p.keyboard.type("a")  # the cursor waited inside the first braces
    expect(source).to_have_value("y = \\frac{a}{b}")
    expect(panel.locator(".side-preview .katex")).to_be_visible()
    expect(panel).to_have_attribute("data-preview", "done")
    panel.get_by_role("button", name="Done").click()
    expect(surface.locator(".mdq-math-display .katex")).to_be_visible()
    assert save(p, project) == DOC + "\n$$\ny = \\frac{a}{b}\n$$\n"
    assert w.errors == []


@pytest.mark.browser
def test_double_dollar_in_a_text_box(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    new_text_block(surface).type("$$")
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel).to_have_attribute("data-kind", "maths")
    expect(surface.locator("textarea.block-input")).to_have_count(0)  # the text box went
    panel.get_by_role("textbox", name="Source").type("E = mc^2")
    panel.get_by_role("textbox", name="Source").press("ControlOrMeta+Enter")
    assert save(p, project) == DOC + "\n$$\nE = mc^2\n$$\n"
    assert w.errors == []


@pytest.mark.browser
def test_a_broken_formula_is_kept_as_text(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    new_text_block(surface).type("$$")
    panel = p.get_by_role("dialog", name="Side editor")
    panel.get_by_role("textbox", name="Source").type("\\frac{a")
    expect(panel).to_have_attribute("data-preview", "error")
    expect(panel.locator(".side-error")).to_contain_text(re.compile("KaTeX|Expected", re.IGNORECASE))
    panel.get_by_role("button", name="Done").click()
    expect(panel).to_be_hidden()
    assert save(p, project) == DOC + "\n$$\n\\frac{a\n$$\n"
    # a formula that would end early is refused (nothing written)
    surface.locator(".mdq-math-display").first.dblclick()
    panel.get_by_role("textbox", name="Source").fill("a\n\nb")
    panel.get_by_role("button", name="Done").click()
    expect(panel).to_be_visible()
    expect(panel.locator(".side-error")).to_contain_text("blank line")
    panel.get_by_role("textbox", name="Source").press("Escape")
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()
    assert w.errors == []


@pytest.mark.browser
def test_inline_maths_from_the_toolbar(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-paragraph", has_text="Some text.").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(5, 9)")  # "text"
    surface.get_by_role("button", name="Inline maths ($...$)").click()
    expect(box).to_have_value("Some $text$.")
    box.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")
    surface.get_by_role("button", name="Inline maths ($...$)").click()
    expect(box).to_have_value("Some $text$.$x$")
    assert box.evaluate("(t) => t.value.slice(t.selectionStart, t.selectionEnd)") == "x"
    box.press("Escape")
    expect(surface.locator(".kind-paragraph .mdq-math .katex").first).to_be_visible()
    assert save(p, project) == "# Notes\n\nSome $text$.$x$\n"
    assert w.errors == []
