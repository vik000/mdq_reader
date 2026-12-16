"""R16.9 Every column takes text. Victor's Mac: after adding columns, only the first could be typed in (it starts with
a block); an empty column had no way in, and the + beside a column's label added a block AFTER the column. Now each
container (a column, a toggle, ...) has "+ Add here" at the bottom of its body, and a column's + adds at its top."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = """# Notes

Intro.

:::columns
::::column
Left text.
::::
::::column
::::
:::

:::details {title="Folded"}
:::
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
    text = (project / "index.md").read_text()
    _, problem = outline(text)
    assert problem is None, (text, problem)
    return text


def add_text(surface, button, words):
    button.click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type(words)
    surface.locator("textarea.block-input").press("Escape")


@pytest.mark.browser
def test_every_column_and_box_has_a_way_in(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    columns = surface.locator('[data-name="column"]')
    expect(columns).to_have_count(2)
    for i in range(2):
        expect(columns.nth(i).get_by_role("button", name="Add a block in this column")).to_have_count(1)
        expect(columns.nth(i).get_by_role("button", name="Add a block at the top of this column")).to_have_count(1)
    expect(surface.locator('[data-name="details"]').get_by_role("button", name="Add a block in this box")).to_have_count(1)
    # the columns container itself has no "Add here": its body holds only columns
    expect(surface.locator('[data-name="columns"] > .container-body > .container-end')).to_have_count(0)
    assert w.errors == []


@pytest.mark.browser
def test_type_in_the_empty_column(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    empty = surface.locator('[data-name="column"]').nth(1)
    add_text(surface, empty.get_by_role("button", name="Add a block in this column"), "Right text.")
    expect(surface.locator('[data-name="column"]').nth(1)).to_contain_text("Right text.")
    text = save(w.page, project)
    assert ":::columns\n::::column\nLeft text.\n::::\n::::column\nRight text.\n::::\n:::\n" in text
    assert w.errors == []


@pytest.mark.browser
def test_add_at_the_end_and_top_of_a_column_and_in_a_new_one(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    first = lambda: surface.locator('[data-name="column"]').first  # redrawn after each edit
    add_text(surface, first().get_by_role("button", name="Add a block in this column"), "Under.")
    expect(first()).to_contain_text("Under.")
    first().locator(".container-label").hover()
    add_text(surface, first().get_by_role("button", name="Add a block at the top of this column"), "Above.")
    expect(first()).to_contain_text("Above.")
    # a column added with the column bar's "+ Right" takes text too
    first().locator(".container-label").hover()
    first().get_by_role("button", name="Add a column to the right").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(3)
    middle = surface.locator('[data-name="column"]').nth(1)
    add_text(surface, middle.get_by_role("button", name="Add a block in this column"), "Middle.")
    expect(surface.locator('[data-name="column"]').nth(1)).to_contain_text("Middle.")
    text = save(w.page, project)
    assert ("::::column\nAbove.\n\nLeft text.\n\nUnder.\n::::\n::::column\nMiddle.\n::::\n::::column\n::::\n:::\n"
            in text)
    assert w.errors == []


@pytest.mark.browser
def test_type_in_an_empty_toggle(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    surface = unlock(w.page)
    toggle = surface.locator('[data-name="details"]')
    add_text(surface, toggle.get_by_role("button", name="Add a block in this box"), "Folded text.")
    expect(surface.locator('[data-name="details"]')).to_contain_text("Folded text.")
    text = save(w.page, project)
    assert ':::details {title="Folded"}\nFolded text.\n:::\n' in text
    assert w.errors == []
