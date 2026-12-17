"""R16.4 Columns. `/columns` inserts 2 to 4 columns (`:::columns` with `::::column`). The columns bar adds a column
or goes back to one column; each column's bar adds a column left or right of it, moves it left or right, or removes
it. A fifth column is refused. Blocks drag between columns, into an empty one too, and only they move."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = """# Notes

Intro.

:::columns
::::column
### Before

Left text.
::::
::::column
### After

Right text.
::::
:::

:::details {title="Folded"}
Inside.
:::
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def layout(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/layout.js').then((m) => m[n](...a))", [name, list(args)])


COLUMNS = [":::columns", "::::column", "A", "::::", "::::column", "B", "::::", ":::"]
COLS = [[1, 3], [4, 6]]


def valid(lines):
    found, problem = outline("\n".join(lines) + "\n")
    assert problem is None, (lines, problem)
    return found


@pytest.mark.browser
def test_add_remove_swap_unwrap(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    added = layout(p, "addColumn", COLUMNS, COLS, 0, 1)
    assert added == [":::columns", "::::column", "A", "::::", "::::column", "::::", "::::column", "B", "::::", ":::"]
    assert sum(1 for b in valid(added) if b.name == "column") == 3
    assert layout(p, "addColumn", COLUMNS, COLS, 0, -1)[1:4] == ["::::column", "::::", "::::column"]
    assert layout(p, "removeColumn", COLUMNS, COLS, 0) == [":::columns", "::::column", "B", "::::", ":::"]
    assert "error" in layout(p, "removeColumn", COLUMNS[:4] + [":::"], [[1, 3]], 0)
    swapped = layout(p, "swapColumn", COLUMNS, COLS, 1, -1)
    assert swapped == [":::columns", "::::column", "B", "::::", "::::column", "A", "::::", ":::"]
    assert layout(p, "swapColumn", swapped, COLS, 0, 1) == COLUMNS
    assert "error" in layout(p, "swapColumn", COLUMNS, COLS, 1, 1)
    assert layout(p, "unwrapColumns", COLUMNS, COLS) == ["A", "", "B"]
    four = layout(p, "columnsText", 4).replace("§", "").split("\n")
    cols = [[1, 3], [4, 5], [6, 7], [8, 9]]
    assert sum(1 for b in valid(four) if b.name == "column") == 4
    assert layout(p, "addColumn", four, cols, 3, 1) == {"error": "At most 4 columns"}
    for n in (2, 3):
        assert sum(1 for b in valid(layout(p, "columnsText", n).replace("§", "x").split("\n")) if b.name == "column") == n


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


@pytest.mark.browser
def test_the_column_bars(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    columns = surface.locator('[data-name="columns"]')
    right = surface.locator('[data-name="column"]').nth(1)
    right.locator(".container-label").click()
    right.get_by_role("button", name="Move the column left").click()
    expect(surface.locator('[data-name="column"]').first).to_contain_text("After")
    right = surface.locator('[data-name="column"]').nth(1)
    right.locator(".container-label").click()
    right.get_by_role("button", name="Add a column to the right").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(3)
    columns.locator(":scope > .container-label").click()
    columns.get_by_role("button", name="Add a column at the end").first.click()
    expect(surface.locator('[data-name="column"]')).to_have_count(4)
    columns.locator(":scope > .container-label").click()
    columns.get_by_role("button", name="Add a column at the end").first.click()
    expect(p.locator("#mdqr-status")).to_have_text("At most 4 columns")
    expect(surface.locator('[data-name="column"]')).to_have_count(4)
    text = save(p, project)
    assert valid(text.split("\n"))
    assert "::::column\n### After\n\nRight text.\n::::\n::::column\n### Before\n\nLeft text.\n::::\n" in text
    last = surface.locator('[data-name="column"]').nth(3)
    last.locator(".container-label").click()
    last.get_by_role("button", name="Remove the column").click()
    expect(surface.locator('[data-name="column"]')).to_have_count(3)
    columns.locator(":scope > .container-label").click()
    columns.get_by_role("button", name="Back to one column").first.click()
    expect(surface.locator('[data-name="column"]')).to_have_count(0)
    assert save(p, project, 2) == DOC.replace(DOC[DOC.index(":::columns"):DOC.index(':::details')],
                                              "### After\n\nRight text.\n\n### Before\n\nLeft text.\n\n")
    assert w.errors == []


@pytest.mark.browser
def test_insert_columns_and_drag_blocks_between_them(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    intro = surface.locator(".kind-paragraph", has_text="Intro.")
    intro.hover()
    intro.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type("/columns")
    menu = surface.get_by_role("listbox", name="Insert a block")
    expect(menu.get_by_role("option")).to_have_count(3)
    menu.get_by_role("option", name="Columns (3)").click()
    # R17.8 (edited on purpose): wait for the new text box; keys typed before it opens are lost (Victor's Mac)
    expect(surface.locator('[data-name="columns"] textarea.block-input')).to_be_focused()
    surface.locator("textarea.block-input").type("First")
    surface.locator("textarea.block-input").press("Escape")
    expect(surface.locator('[data-name="columns"]')).to_have_count(2)
    new = surface.locator('[data-name="columns"]').first
    # drag the toggle into the first column: its fences get longer than the column's
    toggle = surface.locator('[data-name="details"]')
    toggle.locator(".container-label").hover()
    first = surface.locator(".kind-paragraph", has_text="First")
    toggle.locator(".container-label").get_by_role("button", name="Block menu").drag_to(
        first, target_position={"x": 20, "y": 2}, force=True)  # force: Chromium reports the handle as covered
    expect(new.locator('[data-name="details"]')).to_have_count(1)
    # drag "Left text." into the new columns' empty second column: only that block moves
    left = surface.locator(".kind-paragraph", has_text="Left text.")
    left.hover()
    empty = new.locator('[data-name="column"]').nth(1)
    left.get_by_role("button", name="Block menu").drag_to(empty, target_position={"x": 20, "y": 22})
    expect(empty).to_contain_text("Left text.")
    text = save(p, project)
    valid(text.split("\n"))
    assert text.startswith('# Notes\n\nIntro.\n\n:::columns\n::::column\n:::::details {title="Folded"}\nInside.\n:::::\n'
                           "\nFirst\n::::\n::::column\nLeft text.\n::::\n::::column\n::::\n:::\n\n:::columns\n"
                           "::::column\n### Before\n::::\n::::column\n### After\n\nRight text.\n::::\n:::\n")
    assert "\n\n::::\n" not in text  # no blank line left before a column's end
    assert w.errors == []
