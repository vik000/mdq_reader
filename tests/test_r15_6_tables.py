"""R15.6 Tables. A selected table on the block surface has a table bar: add or delete rows and columns, align a
column, header row on or off, sort by a column. A click picks a cell; a double click (or Enter) types in it; Tab goes
on to the next cell. Each change realigns the table's Markdown and is one undo step."""
from __future__ import annotations

import pytest

TABLE = "| Name | Qty |\n| --- | ---: |\n| pears | 10 |\n| apples | 9 |\n"
DOC = f"# Notes\n\n{TABLE}\nLast.\n"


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


def save(p, project):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    return (project / "index.md").read_text()


CASES = [
    # parse then format: aligned, alignment kept, escaped pipes kept in their cell
    (["| a | b |", "|---|:-:|", "| 1 | 2 |"], ["| a   | b   |", "| --- | :-: |", "| 1   | 2   |"]),
    (["a | b", "--- | ---", "x \\| y | z"], ["| a      | b   |", "| ------ | --- |", "| x \\| y | z   |"]),
    (["| a | b |", "| --- | --- |", "| 1 |"], ["| a   | b   |", "| --- | --- |", "| 1   |     |"]),
    (["| a |", "| --- |", "| 1 | 2 |"], None),  # more cells than columns: not edited cell by cell
    (["| a |", "| nope |"], None),
]


@pytest.mark.browser
def test_parse_and_format(serve, open_page, project):
    w = open_page(serve(project, "index.md"))
    p = w.page
    for lines, want in CASES:
        got = p.evaluate("(l) => import('/static/tables.js').then((m) => { const t = m.parseTable(l); "
                         "return t && m.formatTable(t); })", lines)
        assert got == want, (lines, got)


@pytest.mark.browser
def test_type_in_cells_with_tab(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    table = surface.locator(".kind-table")
    table.locator("td", has_text="pears").dblclick()
    cell = table.locator("input.cell-input")
    expect(cell).to_be_focused()
    expect(cell).to_have_value("pears")
    p.keyboard.type("figs | dates")
    p.keyboard.press("Tab")  # kept, and the next cell is typed in
    expect(table.locator("input.cell-input")).to_have_value("10")
    p.keyboard.type("12")
    p.keyboard.press("Enter")
    expect(table.locator("input.cell-input")).to_have_count(0)
    expect(table.locator("td").first).to_have_text("figs | dates")
    assert save(p, project) == ("# Notes\n\n| Name          | Qty |\n| ------------- | --: |\n"
                                "| figs \\| dates | 12  |\n| apples        | 9   |\n\nLast.\n")
    assert w.errors == []


@pytest.mark.browser
def test_rows_columns_align_sort(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    table = surface.locator(".kind-table")
    table.locator("td", has_text="pears").click()
    bar = table.get_by_role("toolbar", name="Table")
    expect(bar).to_be_visible()
    bar.get_by_role("button", name="Sort by the column, A to Z").click()
    expect(table.locator("tbody tr").first).to_contain_text("apples")
    table.locator("td", has_text="apples").click()
    bar.get_by_role("button", name="Add a row below").click()
    expect(table.locator("tbody tr")).to_have_count(3)
    bar.get_by_role("button", name="Add a column to the right").click()
    expect(table.locator("thead th")).to_have_count(3)
    bar.get_by_role("button", name="Centre the column").click()
    bar.get_by_role("button", name="Delete the row").click()
    expect(table.locator("tbody tr")).to_have_count(2)
    assert save(p, project) == ("# Notes\n\n| Name   | Column | Qty |\n| ------ | :----: | --: |\n"
                                "| apples |        | 9   |\n| pears  |        | 10  |\n\nLast.\n")
    assert w.errors == []


@pytest.mark.browser
def test_header_off_and_undo(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    table = surface.locator(".kind-table")
    table.locator("th", has_text="Name").click()
    table.get_by_role("button", name="Header row on or off").click()
    expect(table.locator("tbody tr").first).to_contain_text("Name")
    p.keyboard.press("ControlOrMeta+z")
    expect(table.locator("thead")).to_contain_text("Name")
    assert w.errors == []


@pytest.mark.browser
def test_markdown_button_types_in_the_whole_table(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    table = surface.locator(".kind-table")
    table.locator("td", has_text="pears").click()
    table.get_by_role("button", name="Type in the table as Markdown").click()
    expect(surface.locator("textarea.block-input")).to_have_value(TABLE.rstrip("\n"))
    assert w.errors == []
