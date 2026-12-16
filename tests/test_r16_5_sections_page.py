"""R16.5 Section and page layout. Hovering a heading shows its section (the heading and the blocks up to the next
heading of its level or higher); the heading's bar splits the section into two columns and back, moves it up or
down past a section of its level, collapses it into a toggle, or copies a link to it. The page bar lays the whole
body (after the front matter and the title) out in 1, 2 or 3 columns. Every change keeps every heading and block,
compiles, and is one undo step."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = """---
title: Notes
---
# Notes

Intro.

## Alpha

Alpha one.

- a1
- a2

:::details {title="Folded"}
Inside.
:::

## Beta

Beta one.

### Beta child

Child text.

## Gamma

Gamma one.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def layout(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/layout.js').then((m) => m[n](...a))", [name, list(args)])


def valid(text):
    found, problem = outline(text)
    assert problem is None, problem
    return found


@pytest.mark.browser
def test_units_and_arrange(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    lines = ["P one.", "", "- a", "- b", "", "Q."]
    units = layout(p, "unitsOf", lines, [[0, 0], [2, 2], [3, 3], [5, 5]])
    assert units == [["P one."], ["- a", "- b"], ["Q."]]  # a tight list stays together
    assert layout(p, "arrange", units, 1) == lines
    two = layout(p, "arrange", units, 2, 3)
    assert two == [":::columns", "::::column", "P one.", "", "- a", "- b", "::::", "::::column", "Q.", "::::", ":::"]
    three = layout(p, "arrange", units, 3, 4)
    assert three[0] == "::::columns" and three.count(":::::column") == 3
    assert layout(p, "arrange", [["only"]], 2, 3) == [":::columns", "::::column", "only", "::::", "::::column",
                                                      "::::", ":::"]
    assert layout(p, "sectionToToggle", 'Say "hi"', [["a"], ["b"]], 3) == [':::details {title="Say \\"hi\\""}', "a",
                                                                           "", "b", ":::"]


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def save(p, project, version):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return (project / "index.md").read_text()


def headings(text):
    return [line for line in text.split("\n") if line.startswith("#")]


def heading_bar(surface, name):
    heading = surface.locator(".kind-heading").filter(has=surface.page.get_by_role("heading", name=name, exact=True))
    heading.hover()
    return heading


@pytest.mark.browser
def test_hovering_a_heading_shows_its_section(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    heading_bar(surface, "Beta")
    section = surface.locator(".in-section")
    expect(section).to_have_count(4)  # Beta, Beta one., Beta child, Child text.
    expect(section.last).to_contain_text("Child text.")
    heading_bar(surface, "Beta child")
    expect(section).to_have_count(2)
    assert w.errors == []


@pytest.mark.browser
def test_split_a_section_into_columns_and_back(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    alpha = heading_bar(surface, "Alpha")
    alpha.get_by_role("button", name="Split the section into two columns").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(2)
    text = save(p, project, 1)
    valid(text)
    assert headings(text) == headings(DOC)
    assert "## Alpha\n\n:::columns\n::::column\nAlpha one.\n\n- a1\n- a2\n::::\n::::column\n" in text
    assert ':::::details {title="Folded"}\nInside.\n:::::\n::::\n:::\n\n## Beta' in text  # deeper fences
    alpha = heading_bar(surface, "Alpha")
    alpha.get_by_role("button", name="Section back to one column").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(0)
    text = save(p, project, 2)
    valid(text)
    assert text.replace(":::::", ":::") == DOC  # the same blocks (the toggle keeps its longer, valid fences)
    assert w.errors == []


@pytest.mark.browser
def test_undo_gives_back_the_exact_bytes(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    heading_bar(surface, "Alpha").get_by_role("button", name="Split the section into two columns").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(2)
    p.keyboard.press("ControlOrMeta+z")
    expect(surface.locator('[data-name="column"]')).to_have_count(0)
    text = p.evaluate("[...document.querySelector('#mdqr-editor').shadowRoot.querySelectorAll('.cm-line')]"
                      ".map((l) => l.textContent).join('\\n')")
    assert text == DOC
    assert w.errors == []


@pytest.mark.browser
def test_move_a_section_and_collapse_one(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    heading_bar(surface, "Gamma").get_by_role("button", name="Move the section up").click()
    expect(surface.locator(".kind-heading h2").nth(1)).to_have_text("Gamma")
    heading_bar(surface, "Alpha").get_by_role("button", name="Move the section up").click()
    expect(p.locator("#mdqr-status")).to_have_text("There is no section of this level above it")
    heading_bar(surface, "Beta child").get_by_role("button", name="Move the section down").click()
    expect(p.locator("#mdqr-status")).to_have_text("There is no section of this level below it")
    text = save(p, project, 1)
    valid(text)
    assert sorted(headings(text)) == sorted(headings(DOC))
    assert text.index("## Gamma") < text.index("## Beta") and text.endswith("### Beta child\n\nChild text.\n")
    heading_bar(surface, "Beta").get_by_role("button", name="Collapse the section into a toggle").click()
    expect(surface.get_by_role("textbox", name="Toggle title").last).to_have_value("Beta")
    text = save(p, project, 2)
    valid(text)
    assert text.endswith(':::details {title="Beta"}\nBeta one.\n\n### Beta child\n\nChild text.\n:::\n')
    assert w.errors == []


@pytest.mark.browser
def test_copy_a_link_to_a_section(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    heading_bar(surface, "Beta child").get_by_role("button", name="Copy a link to the section").click()
    expect(p.locator("#mdqr-status")).to_contain_text("[[index.md#beta-child]]")
    assert w.errors == []


@pytest.mark.browser
def test_the_page_in_columns(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    bar = surface.get_by_role("toolbar", name="Page layout")
    bar.get_by_role("button", name="The page in 1 column").click()
    expect(p.locator("#mdqr-status")).to_have_text("This is one column already")
    bar.get_by_role("button", name="The page in 2 columns").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(2)
    text = save(p, project, 1)
    valid(text)
    assert text.startswith("---\ntitle: Notes\n---\n# Notes\n\n:::columns\n::::column\nIntro.\n")  # the title stays
    assert headings(text) == headings(DOC)
    surface.get_by_role("toolbar", name="Page layout").get_by_role("button", name="The page in 3 columns").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(3)
    text = save(p, project, 2)
    valid(text)
    assert headings(text) == headings(DOC)
    surface.get_by_role("toolbar", name="Page layout").get_by_role("button", name="The page in 1 column").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(0)
    text = save(p, project, 3)
    assert text.replace(":::::", ":::") == DOC
    assert w.errors == []
