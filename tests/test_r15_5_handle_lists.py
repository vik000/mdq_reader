"""R15.5 Handle and lists. A handle beside each block: drag it to move the block, click it for the block menu (move
up/down, duplicate, delete, turn into). Alt+Shift+Up/Down move the selected block; Tab and Shift+Tab nest a list
item (on the blocks and while typing in it); checklist boxes are ticked on the blocks. Each is one undo step."""
from __future__ import annotations

import pytest

DOC = "# Notes\n\nFirst paragraph.\n\nSecond paragraph.\n\n- one\n- two\n- [ ] task\n\nLast.\n"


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


MOVES = [
    # (lines, s, e, at) -> expected lines: a paragraph past another keeps one blank line around it
    (["a", "", "b", "", "c"], 1, 1, 4, ["b", "", "a", "", "c"]),
    (["a", "", "b", "", "c"], 5, 5, 1, ["c", "", "a", "", "b"]),
    (["a", "", "b"], 1, 1, 4, ["b", "", "a"]),
    # a list item moves inside its list without blank lines
    (["- one", "- two", "- three"], 3, 3, 1, ["- three", "- one", "- two"]),
    (["- one", "- two", "", "p"], 1, 1, 3, ["- two", "- one", "", "p"]),
    # no move
    (["a", "", "b"], 1, 1, 2, None),
]


@pytest.mark.browser
def test_move_lines(serve, open_page, project):
    w = open_page(serve(project, "index.md"))
    p = w.page
    for lines, s, e, at, want in MOVES:
        got = p.evaluate("([l, s, e, at]) => import('/static/blocks.js').then((m) => m.moveLines(l, s, e, at))",
                         [lines, s, e, at])
        assert (got["lines"] if got else None) == want, (lines, s, e, at, got)


@pytest.mark.browser
def test_alt_shift_arrows_move_the_selected_block(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="Second paragraph").click()
    p.keyboard.press("Alt+Shift+ArrowUp")
    expect(surface.locator("[data-mdq-block]").nth(1)).to_contain_text("Second paragraph")
    expect(surface.locator("[data-mdq-block].selected")).to_contain_text("Second paragraph")
    p.keyboard.press("ControlOrMeta+z")  # one undo step
    expect(surface.locator("[data-mdq-block]").nth(1)).to_contain_text("First paragraph")
    p.keyboard.press("ControlOrMeta+Shift+z")
    assert save(p, project).startswith("# Notes\n\nSecond paragraph.\n\nFirst paragraph.\n\n- one")
    assert w.errors == []


@pytest.mark.browser
def test_the_block_menu(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    block = surface.locator("[data-mdq-block]", has_text="Last.")
    block.hover()
    block.get_by_role("button", name="Block menu").click()
    menu = surface.get_by_role("listbox", name="Block menu")
    menu.get_by_role("option", name="Turn into heading 2").click()
    expect(surface.locator("h2")).to_have_text("Last.")
    block = surface.locator("[data-mdq-block]", has_text="First paragraph")
    block.hover()
    block.get_by_role("button", name="Block menu").click()
    surface.get_by_role("option", name="Move down").click()
    expect(surface.locator("[data-mdq-block]").nth(1)).to_contain_text("Second paragraph")
    assert save(p, project) == ("# Notes\n\nSecond paragraph.\n\nFirst paragraph.\n\n- one\n- two\n- [ ] task\n\n"
                                "## Last.\n")
    assert w.errors == []


@pytest.mark.browser
def test_drag_a_block_by_its_handle(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    last = surface.locator("[data-mdq-block]", has_text="Last.")
    last.hover()
    target = surface.locator("[data-mdq-block]", has_text="First paragraph")
    last.get_by_role("button", name="Block menu").drag_to(target, target_position={"x": 40, "y": 2})
    expect(surface.locator("[data-mdq-block]").nth(1)).to_contain_text("Last.")
    assert save(p, project).startswith("# Notes\n\nLast.\n\nFirst paragraph.\n")
    assert w.errors == []


@pytest.mark.browser
def test_tab_nests_a_list_item_and_shift_tab_takes_it_out(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="two").click()
    p.keyboard.press("Tab")
    expect(surface.locator('[data-mdq-block][data-indent="2"]', has_text="two")).to_be_visible()
    assert "- one\n  - two\n" in p.evaluate(
        "[...document.querySelector('#mdqr-editor').shadowRoot.querySelectorAll('.cm-line')]"
        ".map((l) => l.textContent).join('\\n')")
    expect(surface.locator("[data-mdq-block].selected")).to_contain_text("two")  # still selected
    p.keyboard.press("Shift+Tab")
    expect(surface.locator("[data-mdq-block][data-indent]")).to_have_count(0)
    # while typing in it
    surface.locator("[data-mdq-block]", has_text="two").dblclick()
    box = surface.locator("textarea.block-input")
    p.keyboard.press("Tab")
    expect(box).to_have_value("  - two")
    p.keyboard.press("Shift+Tab")
    expect(box).to_have_value("- two")
    assert w.errors == []


@pytest.mark.browser
def test_tick_a_checklist_box(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    box = surface.locator("input.task-list-item-checkbox")
    expect(box).to_be_enabled()
    box.click()
    expect(surface.locator("input.task-list-item-checkbox")).to_be_checked()
    expect(surface.locator("textarea")).to_have_count(0)  # ticking does not start typing
    assert "- [x] task\n" in save(p, project)
    assert w.errors == []
