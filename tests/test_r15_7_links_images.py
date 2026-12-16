"""R15.7 Links and images. In a text box, "[[" opens the link menu (the project's documents, filtered as you type) and
Cmd+K opens it with a web address first; a pick writes the link relative to the document. An image pasted or dropped
is copied next to the document (never over a file) and linked; dropped on a block it becomes a block after it.
Cmd+click follows a link on the blocks."""
from __future__ import annotations

import base64

import pytest

DOC = "# Notes\n\nFirst paragraph.\n\nSee [the guide](guide/intro.md).\n"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg==")


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    (tmp_path / "guide").mkdir()
    (tmp_path / "guide" / "intro.md").write_text("# Intro\n")
    (tmp_path / "guide" / "setup.md").write_text("# Setup\n")
    (tmp_path / "photo.png").write_bytes(PNG)
    return tmp_path


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def save(p, path):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    return path.read_text()


RELATIVE = [
    ("index.md", "guide/intro.md", "guide/intro.md"),
    ("guide/intro.md", "guide/setup.md", "setup.md"),
    ("guide/intro.md", "index.md", "../index.md"),
    ("a/b/c.md", "a/d/e.md", "../d/e.md"),
]


@pytest.mark.browser
def test_relative_paths(serve, open_page, project):
    w = open_page(serve(project, "index.md"))
    for src, dst, want in RELATIVE:
        got = w.page.evaluate("([a, b]) => import('/static/blocks.js').then((m) => m.relativePath(a, b))", [src, dst])
        assert got == want, (src, dst, got)


@pytest.mark.browser
def test_double_bracket_opens_the_link_menu(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").dblclick()
    p.keyboard.type(" Read [[set")
    menu = surface.get_by_role("listbox", name="Link to")
    expect(menu.get_by_role("option")).to_have_count(1)
    expect(menu.get_by_role("option")).to_have_text("guide/setup.md")
    p.keyboard.press("Enter")
    box = surface.locator("textarea.block-input")
    expect(box).to_have_value("First paragraph. Read [[guide/setup.md]]")
    p.keyboard.press("Escape")
    assert "First paragraph. Read [[guide/setup.md]]\n" in save(p, project / "index.md")
    assert w.errors == []


@pytest.mark.browser
def test_cmd_k_links_the_selection(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(0, 5)")  # "First"
    p.keyboard.press("ControlOrMeta+k")
    menu = surface.get_by_role("listbox", name="Link to")
    expect(menu.get_by_role("option").first).to_have_text("Web address…")
    menu.get_by_role("option", name="guide/intro.md").click()
    expect(box).to_have_value("[[guide/intro.md|First]] paragraph.")
    assert w.errors == []


@pytest.mark.browser
def test_paste_an_image(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator("[data-mdq-block]", has_text="First paragraph").dblclick()
    p.keyboard.press("End")
    p.keyboard.press("Enter")
    surface.locator("textarea.block-input").evaluate("""(t, b64) => {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        const data = new DataTransfer();
        data.items.add(new File([bytes], "photo.png", { type: "image/png" }));
        t.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
    }""", base64.b64encode(PNG).decode())
    box = surface.locator("textarea.block-input")
    expect(box).to_have_value("First paragraph.\n![photo](<photo 2.png>)")  # never over photo.png
    assert (project / "photo 2.png").read_bytes() == PNG
    p.keyboard.press("Escape")
    expect(surface.locator('img[src="/doc/photo%202.png"]')).to_be_visible()
    assert w.errors == []


@pytest.mark.browser
def test_drop_an_image_on_a_block(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    block = surface.locator("[data-mdq-block]", has_text="First paragraph")
    block.evaluate("""(el, b64) => {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        const data = new DataTransfer();
        data.items.add(new File([bytes], "chart.png", { type: "image/png" }));
        el.dispatchEvent(new DragEvent("dragover", { dataTransfer: data, bubbles: true, cancelable: true }));
        el.dispatchEvent(new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true }));
    }""", base64.b64encode(PNG).decode())
    expect(surface.locator('img[src="/doc/chart.png"]')).to_be_visible()
    assert save(p, project / "index.md") == "# Notes\n\nFirst paragraph.\n\n![chart](chart.png)\n\nSee [the guide](guide/intro.md).\n"
    assert w.errors == []


@pytest.mark.browser
def test_cmd_click_follows_a_link(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    link = surface.locator("a", has_text="the guide")
    link.click()  # selects the block: the page stays
    expect(surface.locator("[data-mdq-block].selected")).to_contain_text("See the guide")
    link.click(modifiers=["ControlOrMeta"])
    expect(p.locator("#mdqr-edit-path")).to_have_text("guide/intro.md")  # still editing, now that document
    expect(p.locator("#mdqr-blocks h1")).to_have_text("Intro")
    assert w.errors == []
