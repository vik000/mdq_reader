"""R16.3 Toggles. `/toggle` inserts `:::details {title="..."}` (with longer fences inside a container). The title is
typed in place on the toggle's frame (quotes and backslashes escaped); opening or closing the toggle is the
reader's view only and writes nothing. The toggle bar turns it into a callout or removes it (its blocks stay)."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = """# Notes

:::details {title="More" id="x"}
Inside.
:::

:::columns
::::column
Left.
::::
::::column
Right.
::::
:::
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def layout(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/layout.js').then((m) => m[n](...a))", [name, list(args)])


TITLES = [
    ('He said "hi"', r'He said \"hi\"'),
    ("back\\slash", "back\\\\slash"),
    ("two\nlines", "two lines"),
    ("", ""),
]


@pytest.mark.browser
def test_titles_are_escaped(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    for title, written in TITLES:
        line = layout(p, "setTitle", ':::details {title="Old" id="x"}', title)
        assert line == f':::details {{title="{written}" id="x"}}'
        found, problem = outline(f"{line}\nx\n:::\n")
        assert problem is None
        assert dict(found[0].attrs)["title"] == title.replace("\n", " ")
    assert layout(p, "setTitle", ":::details", "T") == ':::details {title="T"}'
    assert layout(p, "setTitle", ':::details{summary="S"}', "T") == ':::details{title="T" summary="S"}'
    assert layout(p, "setTitle", ":::details {}", "T") == ':::details {title="T"}'


@pytest.mark.browser
def test_callout_and_unwrap(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    lines = [':::details {title="Tip"}', "One.", "", "- two", ":::"]
    assert layout(p, "toggleToCallout", lines, "Tip") == ["> [!TIP]", "> One.", ">", "> - two"]
    assert layout(p, "toggleToCallout", lines, "My notes") == ["> [!NOTE]", "> **My notes**", ">", "> One.", ">",
                                                               "> - two"]
    assert "error" in layout(p, "toggleToCallout", lines, "Tip", True)
    assert layout(p, "unwrap", lines) == ["One.", "", "- two"]
    assert layout(p, "deepen", ":::columns\n::::column\nx\n::::\n:::", 5) == \
        ":::::columns\n::::::column\nx\n::::::\n:::::"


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
def test_type_the_title_and_open_or_close(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    toggle = surface.locator(".kind-container").first
    toggle.get_by_role("button", name="Close the toggle").click()
    expect(toggle.locator(".container-body")).to_be_hidden()
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()  # nothing written
    surface.get_by_role("button", name="Open the toggle").click()
    expect(toggle.locator(".container-body")).to_be_visible()
    title = surface.get_by_role("textbox", name="Toggle title")
    expect(title).to_have_value("More")
    title.fill('Read "this"')
    title.press("Backspace")  # stays in the title: the toggle is not removed
    title.press("Enter")
    expect(surface.get_by_role("textbox", name="Toggle title")).to_have_value('Read "this')
    text = save(p, project)
    assert text == DOC.replace('title="More"', 'title="Read \\"this"')
    assert outline(text)[1] is None
    # closed survives a redraw (it is the reader's view state)
    surface.get_by_role("button", name="Close the toggle").click()
    surface.locator(".kind-paragraph", has_text="Left.").click()
    p.keyboard.press("ControlOrMeta+d")  # an edit: the surface is redrawn
    expect(surface.get_by_role("button", name="Open the toggle")).to_be_visible()
    assert w.errors == []


@pytest.mark.browser
def test_insert_a_toggle_in_a_column(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    # a new block after "Left." via its +, then /toggle
    left = surface.locator(".kind-paragraph", has_text="Left.")
    left.hover()
    left.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type("/toggle")
    surface.get_by_role("option", name="Toggle (details)").click()
    # R17.8 (edited on purpose): wait for the new text box; keys typed before it opens are lost (Victor's Mac)
    expect(surface.locator('[data-name="details"] textarea.block-input')).to_be_focused()
    surface.locator("textarea.block-input").type("Hidden")
    surface.locator("textarea.block-input").press("Escape")
    expect(surface.get_by_role("textbox", name="Toggle title")).to_have_count(2)
    text = save(p, project)
    assert '::::column\nLeft.\n\n:::::details {title="Details"}\nHidden\n:::::\n::::' in text
    assert outline(text)[1] is None
    assert w.errors == []


@pytest.mark.browser
def test_the_toggle_bar(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    toggle = surface.locator('[data-name="details"]')
    toggle.locator(".container-label").click()
    toggle.get_by_role("button", name="Turn into a callout").click()
    expect(surface.locator(".kind-callout")).to_contain_text("More")
    assert save(p, project).startswith("# Notes\n\n> [!NOTE]\n> **More**\n>\n> Inside.\n\n:::columns")
    p.keyboard.press("ControlOrMeta+z")
    toggle = surface.locator('[data-name="details"]')  # back after the undo's redraw
    toggle.locator(".container-label").click()
    toggle.get_by_role("button", name="Remove the toggle, keep its blocks").click()
    expect(surface.locator(".kind-container")).to_have_count(3)  # the columns and their two columns
    assert save(p, project, 2).startswith("# Notes\n\nInside.\n\n:::columns")
    assert w.errors == []
